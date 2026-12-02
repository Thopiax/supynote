"""Regression: a date with no recognized text must not write/clobber a .md file.

Root cause (merger.py): markdown was written unconditionally, so a date whose
.note pages lack on-device text recognition produced a 0-byte file that
overwrote a previously-good entry. The guard skips the write when content is
empty.
"""

from pathlib import Path

from supynote.merger import DateBasedMerger, MergeConfig


OUT_DIR = "md"  # markdown_output_dir; must not be a substring of the .note paths


def _merger(directory: Path, date_str: str, extracted):
    """Merger over `directory` with date-grouping + extraction stubbed, so the
    test exercises only the write/skip branch (no supernotelib, no real .note)."""
    (directory / f"{date_str}.note").write_bytes(b"")  # glob needs a .note present
    m = DateBasedMerger(MergeConfig(markdown_output_dir=OUT_DIR, verbose=True))
    m._group_files_by_date = lambda files: (
        {date_str: [(directory / f"{date_str}.note", 0.0)]},
        0,
        [],
    )
    m._extract_text_from_note = lambda _p, root=None: extracted
    return m


def test_empty_extraction_does_not_clobber_existing(tmp_path):
    existing = tmp_path / OUT_DIR / "2026-06-15.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("# real content\n- kept", encoding="utf-8")

    _merger(tmp_path, "2026-06-15", extracted=None).merge_markdown_by_date(tmp_path)

    assert existing.read_text(encoding="utf-8") == "# real content\n- kept"


def test_empty_extraction_writes_no_new_file(tmp_path):
    out = tmp_path / OUT_DIR / "2026-06-16.md"

    _merger(tmp_path, "2026-06-16", extracted=None).merge_markdown_by_date(tmp_path)

    assert not out.exists()


def test_real_text_still_writes(tmp_path):
    out = tmp_path / OUT_DIR / "2026-06-17.md"

    _merger(tmp_path, "2026-06-17", extracted=["m. 1 - woke up early"]).merge_markdown_by_date(tmp_path)

    assert out.exists() and out.read_text(encoding="utf-8").strip()


def _merger_with_journals(directory, journals, date_str, extracted):
    m = _merger(directory, date_str, extracted)
    m.config.journals_dir = journals
    return m


def test_fresh_text_overwrites_stale_vault_copy(tmp_path):
    """The regression users hit: good markdown lived in the cache but the vault
    kept a stale/empty copy because the mirror skipped existing files."""
    vault = tmp_path / "vault"
    vault.mkdir()
    stale = vault / "2026-06-18.md"
    stale.write_text("", encoding="utf-8")  # empty file from an earlier sync

    _merger_with_journals(
        tmp_path, vault, "2026-06-18", extracted=["m. 1 - real entry now"]
    ).merge_markdown_by_date(tmp_path)

    assert stale.read_text(encoding="utf-8").strip()  # vault now has the text


def test_empty_extraction_leaves_vault_copy_untouched(tmp_path):
    """Mirror must not clobber a good vault entry when this sync found no text."""
    vault = tmp_path / "vault"
    vault.mkdir()
    good = vault / "2026-06-19.md"
    good.write_text("# kept\n- earlier good text", encoding="utf-8")

    _merger_with_journals(
        tmp_path, vault, "2026-06-19", extracted=None
    ).merge_markdown_by_date(tmp_path)

    assert good.read_text(encoding="utf-8") == "# kept\n- earlier good text"
