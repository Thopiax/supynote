"""Vocabulary of proper nouns handed to the reader as hints."""
import re
import unicodedata
from pathlib import Path


def load_vocab(path: Path) -> list[str]:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [s for s in (line.strip() for line in lines) if s and not s.startswith("#")]


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


def count_terms(text: str, vocab: list[str]) -> int:
    """Distinct vocab terms present in text (case-insensitive, whole words)."""
    haystack = _norm(text)
    return sum(
        1
        for term in {_norm(t) for t in vocab}
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", haystack)
    )
