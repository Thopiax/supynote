"""Per-page read cache. Derived data: deleting the file means a re-read."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

DEFAULT_CACHE = Path.home() / ".cache" / "supynote" / "pages.sqlite"


class PageCache:
    def __init__(self, path: Path = DEFAULT_CACHE):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS pages ("
            " note TEXT, page INTEGER, ink_hash TEXT, reader TEXT, text TEXT, read_at TEXT,"
            " PRIMARY KEY (note, page))"
        )

    def _row(self, note: str, page: int):
        return self._db.execute(
            "SELECT ink_hash, reader, text FROM pages WHERE note=? AND page=?", (note, page)
        ).fetchone()

    def due(self, note: str, page: int, ink_hash: str, reader: str) -> bool:
        row = self._row(note, page)
        return row is None or row[0] != ink_hash or row[1] != reader

    def get(self, note: str, page: int) -> Optional[str]:
        row = self._row(note, page)
        return row[2] if row else None

    def put(self, rows: Iterable[tuple]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, ?, ?)",
                [(*r, now) for r in rows],
            )

    def close(self) -> None:
        self._db.close()
