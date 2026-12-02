import sys
from pathlib import Path

import pytest
from PIL import Image

from supynote.reading.lfm3 import Lfm3Reader, ReaderUnavailable, is_junk, is_list_dump, is_narration

FAKE = [sys.executable, str(Path(__file__).with_name("fake_lfm3_reader.py"))]
VOCAB = [f"Name{i}" for i in range(12)]
IMG = Image.new("RGB", (8, 8), "white")


def reader(monkeypatch, mode):
    monkeypatch.setenv("FAKE_MODE", mode)
    return Lfm3Reader(cmd=FAKE, timeout=10)


def test_is_junk():
    assert is_junk("。" * 300)
    assert is_junk("---\n" * 100)
    assert not is_junk("a short line")
    assert not is_junk("\n".join(f"line {i} with words" for i in range(20)))


def test_is_list_dump():
    assert is_list_dump(" ".join(VOCAB[:9]), VOCAB)
    assert not is_list_dump(" ".join(VOCAB[:8]), VOCAB)


def test_reads_with_vocab(monkeypatch):
    r = reader(monkeypatch, "ok")
    assert r.read([IMG, IMG], VOCAB) == ["page 0 with vocab", "page 1 with vocab"]
    r.close()


def test_junk_retries_without_vocab(monkeypatch):
    r = reader(monkeypatch, "junk")
    assert r.read([IMG], VOCAB) == ["clean read"]


def test_list_dump_retries_without_vocab(monkeypatch):
    r = reader(monkeypatch, "dump")
    assert r.read([IMG], VOCAB) == ["clean read"]


def test_junk_twice_gives_none(monkeypatch):
    r = reader(monkeypatch, "always_junk")
    assert r.read([IMG], VOCAB) == [None]


def test_crash_raises_unavailable(monkeypatch):
    r = reader(monkeypatch, "crash")
    with pytest.raises(ReaderUnavailable):
        r.read([IMG], VOCAB)


def test_death_mid_batch_raises_unavailable(monkeypatch):
    r = reader(monkeypatch, "die_after_one")
    with pytest.raises(ReaderUnavailable):
        r.read([IMG, IMG], VOCAB)


def test_missing_project_raises_unavailable(tmp_path):
    r = Lfm3Reader(project=tmp_path / "nope")
    with pytest.raises(ReaderUnavailable):
        r.read([IMG], [])


def test_temp_pngs_are_removed(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    r = reader(monkeypatch, "ok")
    r.read([IMG], [])
    assert not any(tmp_path.rglob("*.png"))


def test_garbage_line_raises_unavailable(monkeypatch):
    r = reader(monkeypatch, "garbage")
    with pytest.raises(ReaderUnavailable):
        r.read([IMG], VOCAB)


def test_empty_sentinel_gives_none_without_retry(monkeypatch):
    r = reader(monkeypatch, "empty")
    assert r.read([IMG], VOCAB) == [None]  # a retry would have returned "second call"


def test_narration_with_vocab_retries_and_clean_wins(monkeypatch):
    r = reader(monkeypatch, "narrate")
    assert r.read([IMG], VOCAB) == ["clean read"]


def test_always_narrating_gives_none(monkeypatch):
    r = reader(monkeypatch, "always_narrate")
    assert r.read([IMG], VOCAB) == [None]
    assert r.read([IMG], []) == [None]


def test_is_narration_cases_and_known_false_positive():
    assert is_narration("The handwritten text on this page is not visible.")
    assert is_narration("  UNFORTUNATELY I cannot read it")
    assert is_narration("I'm unable to transcribe")
    assert not is_narration("Buy milk\nCall Ada")
    # known false positive, accepted: a real page that starts with one of the prefixes
    assert is_narration("The image of a cat was drawn")
