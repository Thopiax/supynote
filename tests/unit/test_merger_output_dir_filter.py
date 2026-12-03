"""Output dirs are matched by path component under the scanned dir, not by substring of the full path."""
import pytest

from supynote.merger import DateBasedMerger, MergeConfig


def _merger():
    return DateBasedMerger(MergeConfig(pdf_output_dir="pdfs", markdown_output_dir="md"))


def test_data_dir_containing_output_names_as_substrings_is_not_excluded(tmp_path):
    data = tmp_path / "cmdx" / "xpdfsx"
    data.mkdir(parents=True)
    note = data / "20260101_000000.note"
    note.write_bytes(b"")
    assert _merger()._in_output_dir(note, data) is False


def test_files_inside_real_output_subdirs_are_excluded(tmp_path):
    data = tmp_path / "cmdx"
    for sub in ("md", "pdfs"):
        (data / sub).mkdir(parents=True)
        f = data / sub / "a.note"
        f.write_bytes(b"")
        assert _merger()._in_output_dir(f, data) is True
    nested = data / "x" / "md" / "a.note"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(b"")
    assert _merger()._in_output_dir(nested, data) is True


def test_absolute_output_dir_excludes_only_its_contents(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    m = DateBasedMerger(MergeConfig(pdf_output_dir=str(out), markdown_output_dir="md"))
    assert m._in_output_dir(out / "a.pdf", tmp_path) is True
    assert m._in_output_dir(tmp_path / "outer" / "a.pdf", tmp_path) is False


class _Stop(Exception):
    pass


def test_markdown_merge_finds_notes_under_substring_path(tmp_path):
    data = tmp_path / "cmdx" / "xpdfsx"
    data.mkdir(parents=True)
    (data / "20260101_000000.note").write_bytes(b"")
    m = DateBasedMerger(MergeConfig(markdown_output_dir="md"))
    seen = {}

    def capture(files):
        seen["files"] = files
        raise _Stop

    m._group_files_by_date = capture
    with pytest.raises(_Stop):
        m.merge_markdown_by_date(data)
    assert len(seen["files"]) == 1
