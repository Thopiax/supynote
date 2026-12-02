"""Regression: recognized text must be extracted even when the note fails
supernotelib's realtime gate (header FILE_RECOGN_TYPE != '1') or carries an
unexpected per-page status code. The old path went through
TextConverter.convert(), which returns None for the whole note in those cases,
producing empty markdowns despite the text being present.

Fakes only the .note file I/O — the recognition decoder and payload format are
the real supernotelib ones.
"""

import base64
import json

import supernotelib as sn

from supynote.merger import DateBasedMerger, MergeConfig


def _recogn_blob(lines):
    """Build a real base64'd recognition payload: [(y, label), ...]."""
    elements = [
        {"type": "Text", "label": label, "words": [{"bounding-box": {"y": y}}]}
        for y, label in lines
    ]
    return base64.b64encode(json.dumps({"elements": elements}).encode()).decode()


class _FakePage:
    def __init__(self, recogn_blob):
        self._blob = recogn_blob

    def get_recogn_text(self):
        return self._blob


class _FakeNotebook:
    """A note whose header would fail is_realtime_recognition() — the bug case."""

    def __init__(self, pages):
        self._pages = pages

    def get_total_pages(self):
        return len(self._pages)

    def get_page(self, i):
        return self._pages[i]

    def is_realtime_recognition(self):
        return False  # old convert() path would bail here


def test_extracts_text_despite_realtime_gate(monkeypatch, tmp_path):
    nb = _FakeNotebook(
        [_FakePage(_recogn_blob([(10, "woke up early"), (40, "swam before work")]))]
    )
    monkeypatch.setattr(sn, "load_notebook", lambda _p: nb)

    pages = DateBasedMerger(MergeConfig())._extract_text_from_note(tmp_path / "x.note")

    assert pages == ["woke up early\nswam before work"]


def test_pages_without_recognition_are_skipped(monkeypatch, tmp_path):
    nb = _FakeNotebook([_FakePage(None), _FakePage(_recogn_blob([(5, "only this")]))])
    monkeypatch.setattr(sn, "load_notebook", lambda _p: nb)

    pages = DateBasedMerger(MergeConfig())._extract_text_from_note(tmp_path / "x.note")

    assert pages == ["only this"]


def test_fully_unrecognized_note_returns_none(monkeypatch, tmp_path):
    nb = _FakeNotebook([_FakePage(None), _FakePage(None)])
    monkeypatch.setattr(sn, "load_notebook", lambda _p: nb)

    pages = DateBasedMerger(MergeConfig())._extract_text_from_note(tmp_path / "x.note")

    assert pages is None
