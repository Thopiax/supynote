"""macos/sync.sh against a stub `supynote`, and a build of the menu bar app with its self-check."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

MACOS = Path(__file__).resolve().parents[2] / "macos"
pytestmark = pytest.mark.skipif(not MACOS.is_dir(), reason="macos/ is not in the sdist")

STUB = """#!/bin/bash
echo "$@" > "$HOME/called"
printf '%s\n' "$@" > "$HOME/args"
echo "${SUPYNOTE_READER:-unset}" > "$HOME/reader"
case "$STUB_MODE" in
  notfound) echo "❌ No Supernote device found. Use --ip to specify manually."; echo "❌ Command failed"; exit 1 ;;
  unreachable) echo "❌ Error connecting to device: refused"; echo "❌ Command failed"; exit 1 ;;
  updatefail) echo "❌ Error writing 2099-01-01.md: disk full"; echo "❌ Command failed"; exit 1 ;;
  rejected) echo "❌ b.txt: only PDF and EPUB files can be sent."; echo "❌ Command failed"; exit 1 ;;
  *) echo "✅ Command executed successfully" ;;
esac
"""


@pytest.fixture
def sync(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "supynote").write_text(STUB)
    (stub / "supynote").chmod(0o755)
    settings = tmp_path / "sync.env"

    def run(mode="ok", settings_text=None, *args):
        if settings_text is not None:
            settings.write_text(settings_text)
        env = {
            "HOME": str(home),
            "PATH": f"{stub}:/usr/bin:/bin",  # stub first: never a real supynote
            "STUB_MODE": mode,
            "SUPYNOTE_SYNC_ENV": str(settings),
        }
        done = subprocess.run(["/bin/bash", str(MACOS / "sync.sh"), *args], env=env, capture_output=True, text=True)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        return done.returncode, lines[-1] if lines else "", home

    return run


def test_ok_runs_one_download_and_reports_synced(sync):
    code, last, home = sync()
    assert code == 0
    assert last == "✅ Synced."
    assert (home / "called").read_text().split() == ["download", "Note", "--merge-by-date"]


@pytest.mark.parametrize("mode", ["notfound", "unreachable"])
def test_device_out_of_reach(sync, mode):
    code, last, _ = sync(mode)
    assert code == 1
    assert last.startswith("❌ Can’t find your Supernote.")


def test_update_failed(sync):
    code, last, _ = sync("updatefail")
    assert code == 1
    assert last.startswith("❌ Found your Supernote, but couldn’t update the notes.")


def test_after_sync_failure_warns_but_does_not_fail(sync):
    code, last, _ = sync("ok", "SUPYNOTE_AFTER_SYNC='exit 3'\n")
    assert code == 0
    assert last.startswith("⚠️ Synced, but the after-sync command failed.")


def test_after_sync_runs_after_a_good_sync(sync, tmp_path):
    code, last, _ = sync("ok", f"SUPYNOTE_AFTER_SYNC='touch {tmp_path}/after'\n")
    assert code == 0 and last == "✅ Synced."
    assert (tmp_path / "after").exists()


def test_settings_are_exported_to_supynote(sync):
    _, _, home = sync("ok", "SUPYNOTE_READER=lfm3\n")
    assert (home / "reader").read_text().strip() == "lfm3"


def test_works_without_a_settings_file(sync):
    code, _, home = sync()
    assert code == 0
    assert (home / "reader").read_text().strip() == "unset"


def test_missing_journals_dir_fails_before_downloading(sync, tmp_path):
    code, last, home = sync("ok", f"SUPYNOTE_JOURNALS_DIR={tmp_path}/nope\n")
    assert code == 1
    assert last == "❌ Can’t find your journals folder."
    assert not (home / "called").exists()


def test_send_passes_each_filename_as_one_argument(sync):
    names = ["my book.pdf", "it's \"x\" $(touch pwned).epub"]
    code, last, home = sync("ok", None, "--send", *names)
    assert code == 0
    assert last == "✅ Sent to Supernote."
    assert (home / "args").read_text().splitlines() == ["send", *names]
    assert not (home / "pwned").exists()


@pytest.mark.parametrize("mode", ["notfound", "unreachable"])
def test_send_device_out_of_reach(sync, mode):
    code, last, _ = sync(mode, None, "--send", "a.pdf")
    assert code == 1
    assert last == "❌ Can’t find your Supernote. Turn on its screen and Browse & Access, then try again."


def test_send_failure_shows_the_reason(sync):
    code, last, _ = sync("rejected", None, "--send", "b.txt")
    assert code == 1
    assert last == "❌ b.txt: only PDF and EPUB files can be sent."


def test_send_does_not_sync(sync):
    _, _, home = sync("ok", None, "--send", "a.pdf")
    assert "download" not in (home / "called").read_text()


def test_notes_dir_defaults_to_supynote_markdowns(sync):
    _, last, home = sync("ok", None, "--notes-dir")
    assert last == f"{home}/Documents/Supernote/data/markdowns"
    assert not (home / "called").exists()


def test_notes_dir_is_the_journals_dir_when_set(sync, tmp_path):
    _, last, _ = sync("ok", f"SUPYNOTE_JOURNALS_DIR={tmp_path}/journals\n", "--notes-dir")
    assert last == f"{tmp_path}/journals"


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc"), reason="needs macOS and Xcode command line tools")
def test_app_builds_and_passes_self_check(tmp_path):
    env = {**os.environ, "APP_PATH": str(tmp_path / "Sync Supernote.app")}
    env.pop("SIGN_ID", None)
    done = subprocess.run(["/bin/bash", str(MACOS / "build.sh")], env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "ok"
    plist = (tmp_path / "Sync Supernote.app" / "Contents" / "Info.plist").read_text()
    assert "io.github.thopiax.supynote.sync" in plist
    assert "com.adobe.pdf" in plist and "org.idpf.epub-container" in plist and "Alternate" in plist


@pytest.mark.skipif(not shutil.which("perl"), reason="the app starts jobs through perl")
def test_killing_the_job_group_leaves_no_child(tmp_path):
    """The app runs sync.sh as perl -e 'setpgrp(0,0); exec @ARGV' bash ...; killpg must reach supynote, tee and its children."""
    import signal
    import time

    home = tmp_path / "home"
    home.mkdir()
    stub = tmp_path / "bin"
    stub.mkdir()
    marker = f"sleep {os.getpid() % 1000 + 3000}.{time.time_ns() % 1000:03d}"  # a unique command line
    (stub / "supynote").write_text(f"#!/bin/bash\n{marker} &\n{marker}\nwait\n")
    (stub / "supynote").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{stub}:/usr/bin:/bin", "SUPYNOTE_SYNC_ENV": str(tmp_path / "none")}
    job = subprocess.Popen(
        ["/usr/bin/perl", "-e", "setpgrp(0, 0); exec @ARGV", "/bin/bash", str(MACOS / "sync.sh")],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    def alive():
        return subprocess.run(["pgrep", "-f", marker], capture_output=True).returncode == 0

    try:
        deadline = time.time() + 10
        while not alive() and time.time() < deadline:
            time.sleep(0.05)
        assert alive(), "the stub never started its children"
        assert os.getpgid(job.pid) == job.pid
        os.killpg(job.pid, signal.SIGTERM)
        job.wait(timeout=10)
        deadline = time.time() + 10
        while alive() and time.time() < deadline:
            time.sleep(0.05)
        assert not alive(), "a child survived the stop"
    finally:
        subprocess.run(["pkill", "-f", marker])
