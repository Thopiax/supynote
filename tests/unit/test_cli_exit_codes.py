"""Exit codes of `supynote` commands, driven through main() against a fake device on localhost."""
import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pypdf import PdfWriter

from supynote import cli, device_finder


@pytest.fixture(autouse=True)
def tmp_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NO_PROXY", "*")
    for var in ("SUPYNOTE_JOURNALS_DIR", "SUPYNOTE_OUTPUT_DIR", "SUPYNOTE_READER", "SUPYNOTE_ASSETS_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(device_finder, "find_device", lambda: None)  # never scan the real network
    return tmp_path / "home"


def run(monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["supynote", *argv])
    code = cli.main()
    return code, capsys.readouterr().out


def fake_device(files, missing=()):
    """Serve a Supernote-style listing of `files` under /Note; paths in `missing` 404."""
    listing = {"fileList": [{"name": n, "uri": f"/Note/{n}", "isDirectory": False, "date": d} for n, d in files]}

    class Device(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.rstrip("/") == "/Note":
                body = f"<html><script>const json = '{json.dumps(listing)}'</script></html>".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
            elif self.path.rsplit("/", 1)[-1] in missing:
                self.send_response(404)
                body = b""
            else:
                body = b"not really a note"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Device)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def device():
    servers = []

    def start(files, missing=()):
        servers.append(fake_device(files, missing))
        return str(servers[-1].server_port)

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return str(s.getsockname()[1])


NEW = "2099-01-01 00:00"
OLD = "2000-01-01 00:00"


def test_download_without_a_device_fails(monkeypatch, capsys):
    code, out = run(monkeypatch, capsys, "download", "Note")
    assert code == 1
    assert "No Supernote device found" in out
    assert "✅ Command executed successfully" not in out


def test_download_from_an_unreachable_device_fails_and_skips_merge(monkeypatch, capsys):
    code, out = run(monkeypatch, capsys, "--ip", "127.0.0.1", "--port", closed_port(), "download", "Note")
    assert code == 1
    assert "Error connecting to device" in out
    assert "merger" not in out
    assert "✅ Command executed successfully" not in out


def test_download_with_every_file_outside_the_time_range_succeeds(monkeypatch, capsys, device):
    port = device([("20000101_000000.note", OLD)])
    code, out = run(monkeypatch, capsys, "--ip", "127.0.0.1", "--port", port, "download", "Note", "--time-range", "week")
    assert code == 0
    assert "0/0 files" in out


def test_download_with_some_files_failed_warns_and_still_merges(monkeypatch, capsys, device):
    port = device([("20990101_000000.note", NEW), ("20990101_010000.note", NEW)], missing={"20990101_010000.note"})
    code, out = run(monkeypatch, capsys, "--ip", "127.0.0.1", "--port", port, "download", "Note")
    assert code == 0
    assert "1 of 2 files failed" in out
    assert "Starting merger processing" in out


def test_download_with_every_file_failed_fails(monkeypatch, capsys, device):
    port = device([("20990101_000000.note", NEW)], missing={"20990101_000000.note"})
    code, out = run(monkeypatch, capsys, "--ip", "127.0.0.1", "--port", port, "download", "Note")
    assert code == 1
    assert "merger" not in out


def test_merge_with_nothing_to_merge_succeeds(monkeypatch, capsys, tmp_path):
    (tmp_path / "empty").mkdir()
    code, out = run(monkeypatch, capsys, "merge", str(tmp_path / "empty"))
    assert code == 0
    assert "✅ Command executed successfully" in out


def test_merge_with_a_missing_journals_dir_fails(monkeypatch, capsys, tmp_path):
    (tmp_path / "notes").mkdir()
    code, out = run(monkeypatch, capsys, "merge", str(tmp_path / "notes"), "--journals-dir", str(tmp_path / "nope"))
    assert code == 1
    assert "Journals directory not found" in out


def test_merge_write_error_fails(monkeypatch, capsys, tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    pdf = PdfWriter()
    pdf.add_blank_page(width=10, height=10)
    with open(notes / "20990101_000000.pdf", "wb") as f:
        pdf.write(f)
    (notes / "pdfs" / "2099-01-01.pdf").mkdir(parents=True)  # a directory where the merged PDF goes
    code, _ = run(monkeypatch, capsys, "merge", str(notes), "--pdf-only")
    assert code == 1


@pytest.mark.parametrize("argv", [
    ["find"],
    ["list"],
    ["info"],
    ["convert", "does-not-exist"],
    ["validate", "does-not-exist"],
    ["ocr", "does-not-exist"],
])
def test_other_commands_fail_with_exit_1(monkeypatch, capsys, tmp_path, argv):
    monkeypatch.chdir(tmp_path)
    code, out = run(monkeypatch, capsys, *argv)
    assert code == 1
    assert "✅ Command executed successfully" not in out


def test_list_from_an_unreachable_device_fails(monkeypatch, capsys):
    code, _ = run(monkeypatch, capsys, "--ip", "127.0.0.1", "--port", closed_port(), "list")
    assert code == 1
