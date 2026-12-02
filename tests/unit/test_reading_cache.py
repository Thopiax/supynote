from supynote.reading.cache import PageCache

from supynote.reading.lfm3 import READER_ID as R


def test_unknown_page_is_due(tmp_path):
    c = PageCache(tmp_path / "p.sqlite")
    assert c.due("a.note", 0, "h1", R)
    assert c.get("a.note", 0) is None


def test_hit_after_put(tmp_path):
    c = PageCache(tmp_path / "p.sqlite")
    c.put([("a.note", 0, "h1", R, "hello")])
    assert not c.due("a.note", 0, "h1", R)
    assert c.get("a.note", 0) == "hello"


def test_ink_change_is_due(tmp_path):
    c = PageCache(tmp_path / "p.sqlite")
    c.put([("a.note", 0, "h1", R, "hello")])
    assert c.due("a.note", 0, "h2", R)


def test_device_row_upgrades_when_reader_differs(tmp_path):
    c = PageCache(tmp_path / "p.sqlite")
    c.put([("a.note", 0, "h1", "device", "fallback")])
    assert c.due("a.note", 0, "h1", R)


def test_put_overwrites_and_persists(tmp_path):
    p = tmp_path / "sub" / "p.sqlite"
    c = PageCache(p)
    c.put([("a.note", 0, "h1", "device", "old")])
    c.put([("a.note", 0, "h1", R, "new")])
    c.close()
    assert PageCache(p).get("a.note", 0) == "new"


def test_empty_text_is_stored_as_none(tmp_path):
    c = PageCache(tmp_path / "p.sqlite")
    c.put([("a.note", 1, "h", R, None)])
    assert not c.due("a.note", 1, "h", R)
    assert c.get("a.note", 1) is None
