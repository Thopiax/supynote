"""`supynote send` against a fake INBOX on localhost."""
import json
import re
import sys
import unicodedata
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from supynote import cli, device_finder


@pytest.fixture(autouse=True)
def tmp_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(device_finder, "find_device", lambda: None)  # never scan the real network
    return tmp_path / "home"


@pytest.fixture
def inbox():
    """A fake INBOX. `existing` names are listed; `refuse` names are accepted but never listed."""
    state = {"files": {}, "posts": [], "refuse": set(), "listing_broken": False, "quote": "\\u0027"}

    class Device(BaseHTTPRequestHandler):
        def do_GET(self):
            if state["listing_broken"]:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            listing = {"fileList": [{"name": unicodedata.normalize("NFD", n) if state.get("nfd_listing") else n, "uri": f"/INBOX/{n}", "isDirectory": False} for n in state["files"]]}
            payload = json.dumps(listing).replace("'", state["quote"])  # the page wraps the JSON in single quotes
            # more JS with quotes follows the JSON line, as on the real page
            body = f"<html><script>\nconst json = '{payload}';\nconsole.log('json=' + json);\n</script></html>".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
            head, _, rest = raw.partition(b"\r\n\r\n")  # one part: boundary line, headers, body, closing boundary
            data = rest[: rest.rindex(b"\r\n--" + boundary + b"--\r\n")]
            name = re.search(rb'filename="([^"]*)"', head).group(1).decode()  # raw UTF-8, as browsers send
            field = re.search(rb' name="([^"]*)"', head).group(1).decode()
            kind = re.search(rb"Content-Type: (\S+)", head).group(1).decode()
            state["posts"].append((self.path, field, name, kind, data))
            if name not in state["refuse"]:
                state["files"][name] = data
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Device)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["port"] = str(server.server_port)
    yield state
    server.shutdown()
    server.server_close()


def send(monkeypatch, capsys, inbox, *files, port=None):
    monkeypatch.setattr(sys, "argv", ["supynote", "--ip", "127.0.0.1", "--port", port or inbox["port"], "send", *map(str, files)])
    code = cli.main()
    return code, capsys.readouterr().out


def make(tmp_path, name, data=b"%PDF-1.4 bytes \x00\xff"):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_upload_path_field_type_name_and_bytes(monkeypatch, capsys, inbox, tmp_path):
    data = bytes(range(256)) * 5000  # over a megabyte: more than one chunk
    f = make(tmp_path, "Café été 'q' (2).PDF", data)
    code, out = send(monkeypatch, capsys, inbox, f)
    assert code == 0, out
    assert inbox["posts"] == [("/INBOX", "file", f.name, "application/octet-stream", data)]
    assert "Sent" in out


def test_epub_is_accepted(monkeypatch, capsys, inbox, tmp_path):
    code, _ = send(monkeypatch, capsys, inbox, make(tmp_path, "book.epub"))
    assert code == 0 and "book.epub" in inbox["files"]


def test_name_taken_is_never_overwritten(monkeypatch, capsys, inbox, tmp_path):
    inbox["files"]["a.pdf"] = b"annotated"
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "a.pdf"))
    assert code == 0
    assert inbox["files"]["a.pdf"] == b"annotated"
    (new,) = [n for n in inbox["files"] if n != "a.pdf"]
    assert new.startswith("a-") and new.endswith(".pdf")
    assert new in out


def test_unreadable_listing_uses_a_stamped_name_and_cannot_confirm(monkeypatch, capsys, inbox, tmp_path):
    inbox["listing_broken"] = True
    code, _ = send(monkeypatch, capsys, inbox, make(tmp_path, "a.pdf"))
    assert code == 1  # can't confirm it arrived
    assert inbox["posts"][0][2] != "a.pdf"


@pytest.mark.parametrize("name", ["notes.txt", "noext"])
def test_wrong_type_is_rejected_before_any_network_call(monkeypatch, capsys, inbox, tmp_path, name):
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, name), port="1")
    assert code == 1
    assert "only PDF and EPUB" in out and "Error connecting" not in out


def test_missing_file_and_folder_are_rejected(monkeypatch, capsys, inbox, tmp_path):
    (tmp_path / "dir.pdf").mkdir()
    code, out = send(monkeypatch, capsys, inbox, tmp_path / "nope.pdf", tmp_path / "dir.pdf", port="1")
    assert code == 1
    assert out.count("not a file") == 2 and not inbox["posts"]


def test_one_failure_among_several_carries_on(monkeypatch, capsys, inbox, tmp_path):
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "a.pdf"), make(tmp_path, "b.txt"), make(tmp_path, "c.pdf"))
    assert code == 1
    assert set(inbox["files"]) == {"a.pdf", "c.pdf"}
    assert "❌ b.txt" in out


def test_missing_after_upload_is_a_failure(monkeypatch, capsys, inbox, tmp_path):
    inbox["refuse"].add("a.pdf")
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "a.pdf"))
    assert code == 1
    assert "did not show up" in out and "✅ Sent" not in out


def test_unreachable_device_fails(monkeypatch, capsys, inbox, tmp_path):
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "a.pdf"), port="1")
    assert code == 1
    assert "❌ a.pdf: Error connecting to device" in out


@pytest.mark.parametrize("quote", ["'", "\\'", "\\u0027"])
def test_apostrophes_in_listed_names_do_not_break_the_listing(monkeypatch, capsys, inbox, tmp_path, quote):
    inbox["quote"] = quote
    inbox["files"]["it's here.pdf"] = b"old"
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "it's here.pdf"), make(tmp_path, "b.pdf"))
    assert code == 0, out
    assert inbox["files"]["it's here.pdf"] == b"old"  # collision seen, so stamped, not overwritten
    assert "b.pdf" in inbox["files"] and len(inbox["files"]) == 3


def test_nfd_and_nfc_names_are_the_same_name(monkeypatch, capsys, inbox, tmp_path):
    inbox["files"][unicodedata.normalize("NFC", "café.pdf")] = b"old"
    code, _ = send(monkeypatch, capsys, inbox, make(tmp_path, unicodedata.normalize("NFD", "café.pdf")))
    assert code == 0
    assert inbox["files"][unicodedata.normalize("NFC", "café.pdf")] == b"old"
    assert all(n == unicodedata.normalize("NFC", n) for n in inbox["files"])
    assert len(inbox["files"]) == 2


def test_listing_stored_as_nfd_still_confirms_the_upload(monkeypatch, capsys, inbox, tmp_path):
    inbox["nfd_listing"] = True
    code, out = send(monkeypatch, capsys, inbox, make(tmp_path, "café.pdf"))
    assert code == 0, out
