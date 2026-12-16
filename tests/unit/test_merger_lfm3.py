import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import supernotelib as sn
from PIL import Image

from supynote import merger as merger_mod
from supynote.merger import DateBasedMerger, MergeConfig
from supynote.reading.cache import PageCache
from supynote.reading.lfm3 import READER_ID, Lfm3Reader

FAKE = [sys.executable, str(Path(__file__).with_name("fake_lfm3_reader.py"))]


def _blob(label):
    el = [{"type": "Text", "label": label, "words": [{"bounding-box": {"y": 1}}]}]
    return base64.b64encode(json.dumps({"elements": el}).encode()).decode()


class Page:
    def __init__(self, ink, device):
        self._ink, self._device = ink, device

    def get_totalpath(self):
        return self._ink

    def get_recogn_text(self):
        return _blob(self._device) if self._device else None


class Notebook:
    def __init__(self, pages):
        self.pages = pages

    def get_total_pages(self):
        return len(self.pages)

    def get_page(self, i):
        return self.pages[i]


def _setup(monkeypatch, tmp_path, pages, mode="ok"):
    nb = Notebook(pages)
    monkeypatch.setattr(sn, "load_notebook", lambda _p: nb)
    monkeypatch.setattr(merger_mod, "render_page", lambda _nb, _i: Image.new("RGB", (8, 8), "white"))
    monkeypatch.setenv("FAKE_MODE", mode)
    cfg = MergeConfig(reader="lfm3", cache_path=tmp_path / "c.sqlite", vocab_path=tmp_path / "none.txt")
    m = DateBasedMerger(cfg)
    m._lfm3 = Lfm3Reader(cmd=FAKE, timeout=10)
    return m, nb


def test_default_reader_never_spawns_or_caches(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPYNOTE_READER", raising=False)
    nb = Notebook([Page(b"ink", "device text")])
    monkeypatch.setattr(sn, "load_notebook", lambda _p: nb)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spawned")))
    m = DateBasedMerger(MergeConfig(cache_path=tmp_path / "c.sqlite"))
    assert m.config.reader == "device"
    assert m._extract_text_from_note(tmp_path / "x.note") == ["device text"]
    assert not (tmp_path / "c.sqlite").exists()


def test_lfm3_reads_every_page_including_ones_without_device_text(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "device a"), Page(b"b", None)])
    assert m._extract_text_from_note(tmp_path / "x.note") == ["page 0", "page 1"]


def test_second_run_hits_cache(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")])
    m._extract_text_from_note(tmp_path / "x.note")
    m._lfm3 = Lfm3Reader(cmd=[sys.executable, "-c", "import sys; sys.exit(1)"], timeout=10)  # would fail if asked
    assert m._extract_text_from_note(tmp_path / "x.note") == ["page 0"]


def test_ink_change_rereads(monkeypatch, tmp_path):
    m, nb = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")])
    m._extract_text_from_note(tmp_path / "x.note")
    nb.pages[0] = Page(b"a2", "device a")
    cache = PageCache(tmp_path / "c.sqlite")
    assert cache.due("x.note", 0, hashlib.sha256(b"a2").hexdigest(), READER_ID)


def test_reader_failure_falls_back_to_device_and_marks_row(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")], mode="crash")
    assert m._extract_text_from_note(tmp_path / "x.note") == ["device a"]
    cache = PageCache(tmp_path / "c.sqlite")
    assert cache.due("x.note", 0, hashlib.sha256(b"a").hexdigest(), READER_ID)  # device row upgrades next run


def test_guard_failure_uses_device_text_but_is_not_due_again(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")], mode="always_junk")
    assert m._extract_text_from_note(tmp_path / "x.note") == ["device a"]
    cache = PageCache(tmp_path / "c.sqlite")
    assert not cache.due("x.note", 0, hashlib.sha256(b"a").hexdigest(), READER_ID)


def test_reread_ignores_cache(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")])
    m._extract_text_from_note(tmp_path / "x.note")
    m.config.reread = True
    m._lfm3 = Lfm3Reader(cmd=FAKE, timeout=10)
    monkeypatch.setenv("FAKE_MODE", "crash")
    assert m._extract_text_from_note(tmp_path / "x.note") == ["device a"]


def test_key_is_relative_to_root(monkeypatch, tmp_path):
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "d")])
    m._extract_text_from_note(tmp_path / "Note" / "x.note", root=tmp_path)
    assert PageCache(tmp_path / "c.sqlite").get("Note/x.note", 0) == "page 0"


def test_corrections_applied_at_output_cache_keeps_raw(monkeypatch, tmp_path):
    vocab = tmp_path / "v.txt"
    vocab.write_text("Ada <- page\n")
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "d")])
    m.config.vocab_path = vocab
    assert m._extract_text_from_note(tmp_path / "x.note") == ["Ada 0 with vocab"]
    assert PageCache(tmp_path / "c.sqlite").get("x.note", 0) == "page 0 with vocab"


def test_render_error_in_one_note_falls_back_and_next_note_still_reads(monkeypatch, tmp_path):
    m, nb = _setup(monkeypatch, tmp_path, [Page(b"a", "device a")])

    def boom(_nb, _i):
        raise ValueError("bad page")

    monkeypatch.setattr(merger_mod, "render_page", boom)
    assert m._extract_text_from_note(tmp_path / "x.note") == ["device a"]
    cache = PageCache(tmp_path / "c.sqlite")
    assert cache.due("x.note", 0, hashlib.sha256(b"a").hexdigest(), READER_ID)  # retries next run
    assert m._lfm3_dead is None
    monkeypatch.setattr(merger_mod, "render_page", lambda _nb, _i: Image.new("RGB", (8, 8), "white"))
    assert m._extract_text_from_note(tmp_path / "y.note") == ["page 0"]


def test_line_arrow_env_normalizes_output_cache_keeps_raw(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPYNOTE_LINE_ARROW", "↳")
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "d")])
    m._lfm3 = Lfm3Reader(cmd=[sys.executable, "-c", (
        "import sys, json\n"
        "for l in sys.stdin:\n"
        "    r = json.loads(l)\n"
        "    print(json.dumps({'id': r['id'], 'text': 'top\\n-> child', 's': 0}), flush=True)\n"
    )], timeout=10)
    assert m._extract_text_from_note(tmp_path / "x.note") == ["top\n↳ child"]
    assert PageCache(tmp_path / "c.sqlite").get("x.note", 0) == "top\n-> child"


def test_line_arrow_env_unset_leaves_output(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPYNOTE_LINE_ARROW", raising=False)
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "d")])
    m._lfm3 = Lfm3Reader(cmd=[sys.executable, "-c", (
        "import sys, json\n"
        "for l in sys.stdin:\n"
        "    r = json.loads(l)\n"
        "    print(json.dumps({'id': r['id'], 'text': '-> child', 's': 0}), flush=True)\n"
    )], timeout=10)
    assert m._extract_text_from_note(tmp_path / "x.note") == ["-> child"]


def test_key_is_the_same_from_cache_root_and_its_note_subfolder(monkeypatch, tmp_path):
    downloads = tmp_path / "downloads"
    monkeypatch.setattr(merger_mod, "DEFAULT_CACHE", downloads / "pages.sqlite")
    note = downloads / "Note" / "x.note"
    m, _ = _setup(monkeypatch, tmp_path, [Page(b"a", "d")])
    m._extract_text_from_note(note, root=downloads)  # `supynote merge`
    assert m._pages_read == 1
    m2 = DateBasedMerger(m.config)
    m2._lfm3 = Lfm3Reader(cmd=[sys.executable, "-c", "import sys; sys.exit(1)"], timeout=10)  # would fail if asked
    assert m2._extract_text_from_note(note, root=downloads / "Note") == ["page 0"]  # `download Note --merge-by-date`
    assert m2._pages_read == 0
    assert PageCache(tmp_path / "c.sqlite").get("Note/x.note", 0) == "page 0"
