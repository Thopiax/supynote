"""A SIGKILL in the middle of a write must leave the old file, never a truncated one.

Each writer a sync goes through runs in a child process that kills itself at the commit
point (`os.replace`) or mid-write; the parent checks what is left on disk.
"""
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parents[2]
KILL_AT_REPLACE = """
import os, signal, supynote.atomic as a
KILL_AT = {n}
calls = []
real = os.replace
def replace(*x):
    calls.append(x)
    if len(calls) == KILL_AT:
        os.kill(os.getpid(), signal.SIGKILL)
    real(*x)
a.os.replace = replace
"""


def child(code: str, kill_at: int = 1) -> int:
    done = subprocess.run(
        [sys.executable, "-c", KILL_AT_REPLACE.format(n=kill_at) + textwrap.dedent(code)],
        cwd=ROOT, env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60,
    )
    return done.returncode


def killed(code, kill_at=1):
    assert child(code, kill_at) == -signal.SIGKILL


def pdf_bytes(path: Path, pages=1) -> None:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=10, height=10)
    with open(path, "wb") as f:
        w.write(f)


def test_atomic_open_killed_mid_write_keeps_the_old_file(tmp_path):
    target = tmp_path / "a.bin"
    target.write_bytes(b"old")
    code = f"""
        from pathlib import Path
        import time
        from supynote.atomic import atomic_open
        with atomic_open(Path({str(target)!r})) as f:
            f.write(b"half"); f.flush(); os.kill(os.getpid(), signal.SIGKILL)
    """
    killed(code)
    assert target.read_bytes() == b"old"


def test_atomic_open_killed_before_first_write_leaves_no_file(tmp_path):
    target = tmp_path / "a.bin"
    killed(f"""
        from pathlib import Path
        from supynote.atomic import atomic_open
        with atomic_open(Path({str(target)!r})) as f:
            f.write(b"all of it")
    """)
    assert not target.exists()


def test_atomic_copy_killed_keeps_the_old_file(tmp_path):
    src, dst = tmp_path / "s", tmp_path / "d"
    src.write_text("new")
    dst.write_text("old")
    killed(f"""
        from pathlib import Path
        from supynote.atomic import atomic_copy
        atomic_copy(Path({str(src)!r}), Path({str(dst)!r}))
    """)
    assert dst.read_text() == "old"


def test_merged_pdf_writer(tmp_path):
    (tmp_path / "pdfs").mkdir()
    pdf_bytes(tmp_path / "20990101_000000.pdf")
    pdf_bytes(tmp_path / "pdfs" / "2099-01-01.pdf", pages=3)
    old = (tmp_path / "pdfs" / "2099-01-01.pdf").read_bytes()
    killed(f"""
        from pathlib import Path
        from supynote.merger import DateBasedMerger, MergeConfig
        DateBasedMerger(MergeConfig()).merge_pdfs_by_date(Path({str(tmp_path)!r}))
    """)
    assert (tmp_path / "pdfs" / "2099-01-01.pdf").read_bytes() == old


MARKDOWN = """
    from pathlib import Path
    from supynote.merger import DateBasedMerger, MergeConfig
    d = Path({d!r})
    m = DateBasedMerger(MergeConfig(markdown_output_dir="md", journals_dir=Path({v!r})))
    m._group_files_by_date = lambda files: ({{"2099-01-01": [(d / "x.note", 0.0)]}}, 0, [])
    m._extract_text_from_note = lambda _p, root=None: ["m. 1 - new text"]
    m.merge_markdown_by_date(d)
"""


@pytest.mark.parametrize("kill_at, cache_old, vault_old", [(1, True, True), (2, False, True)])
def test_markdown_and_journals_mirror_writers(tmp_path, kill_at, cache_old, vault_old):
    (tmp_path / "x.note").write_bytes(b"")
    (tmp_path / "md").mkdir()
    (tmp_path / "vault").mkdir()
    (tmp_path / "md" / "2099-01-01.md").write_text("old cache")
    (tmp_path / "vault" / "2099-01-01.md").write_text("old journal")
    killed(MARKDOWN.format(d=str(tmp_path), v=str(tmp_path / "vault")), kill_at)
    # kill 1: the dated markdown is mid-commit; kill 2: the mirror into the journals dir is
    assert ((tmp_path / "md" / "2099-01-01.md").read_text() == "old cache") == cache_old
    assert (tmp_path / "vault" / "2099-01-01.md").read_text() == "old journal"


def test_pdf_converter_writer(tmp_path):
    note = tmp_path / "n.note"
    note.write_bytes(b"x" * 200)
    out = tmp_path / "n.pdf"
    out.write_bytes(b"old pdf")
    killed(f"""
        import types
        from pathlib import Path
        import supynote.converter as c
        class Book:
            def get_total_pages(self): return 1
        class Conv:
            def __init__(self, nb): pass
            def convert(self, **kw): return b"%PDF-new"
        c.sn = types.SimpleNamespace(load_notebook=lambda p, policy=None: Book(),
                                     converter=types.SimpleNamespace(PdfConverter=Conv))
        c.PDFConverter().convert_file(Path({str(note)!r}), Path({str(out)!r}), skip_existing=False)
    """)
    assert out.read_bytes() == b"old pdf"


# --- the .note download: a kill mid-stream, then the next sync fetches it again -------------------

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BODY = b"N" * 200_000


@pytest.fixture
def slow_device():
    """Serves BODY; with `stall` set, sends half, then hangs until released."""
    state = {"stall": threading.Event(), "release": threading.Event()}

    class Device(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            if state["stall"].is_set():
                self.wfile.write(BODY[: len(BODY) // 2])
                self.wfile.flush()
                state["release"].wait(30)
                return
            self.wfile.write(BODY)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Device)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["port"] = server.server_port
    yield state
    state["release"].set()
    server.shutdown()
    server.server_close()


def download_child(port, home, target, info):
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(f"""
            import asyncio, aiohttp
            from pathlib import Path
            from supynote.supernote import Supernote
            async def main():
                s = Supernote("127.0.0.1", "{port}")
                s._session = aiohttp.ClientSession()
                print(await s._download_file_async("/Note/a.note", Path({str(target)!r}), remote_file_info={info!r}))
                await s._session.close()
            asyncio.run(main())
        """)],
        cwd=ROOT, env={"PYTHONPATH": str(ROOT), "HOME": str(home), "NO_PROXY": "*", "PATH": "/usr/bin:/bin"},
        stdout=subprocess.PIPE, text=True,
    )


@pytest.mark.parametrize("had_old", [False, True])
def test_download_killed_mid_stream_then_fetched_again(slow_device, tmp_path, had_old):
    target = tmp_path / "Note" / "a.note"
    target.parent.mkdir()
    if had_old:
        target.write_bytes(b"older complete copy")
    # without an old copy the listing has no size: the old code would have trusted a truncated file
    info = {"name": "a.note", "size": len(BODY)} if had_old else {"name": "a.note"}
    slow_device["stall"].set()
    proc = download_child(slow_device["port"], tmp_path / "home", target, info)
    part = target.with_name(".a.note.part")
    deadline = time.time() + 20
    while time.time() < deadline and not (part.exists() and part.stat().st_size > 0):
        time.sleep(0.05)
    assert part.exists() and part.stat().st_size > 0, "the stream never started"
    proc.kill()
    proc.wait()
    # never a truncated .note under its real name
    assert (target.read_bytes() == b"older complete copy") if had_old else not target.exists()

    slow_device["stall"].clear()
    slow_device["release"].set()
    again = download_child(slow_device["port"], tmp_path / "home", target, info)
    assert again.communicate(timeout=30)[0].strip().splitlines()[-1] == "True"
    assert target.read_bytes() == BODY
    assert not part.exists()
