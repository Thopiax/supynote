"""Vocabulary of proper nouns handed to the reader as hints."""
import re
import unicodedata
from pathlib import Path


def _entries(path: Path) -> list[tuple[str, list[str]]]:
    """(term, misreadings) per non-comment line; `Term <- Miss1, Miss2` syntax."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in (l.strip() for l in lines):
        if not line or line.startswith("#"):
            continue
        term, _, rest = line.partition("<-")
        misreads = [m.strip() for m in rest.split(",") if m.strip()]
        if term.strip():
            out.append((term.strip(), misreads))
    return out


def load_vocab(path: Path) -> list[str]:
    return [term for term, _ in _entries(path)]


def load_corrections(path: Path) -> dict[str, str]:
    """Map each recurring misreading to its term."""
    return {m: term for term, misreads in _entries(path) for m in misreads}


def apply_corrections(text: str, corrections: dict[str, str]) -> str:
    """Exact, case-sensitive, whole-word replacement; longest misreading first."""
    if not corrections:
        return text
    keys = sorted(corrections, key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(k) for k in keys) + r")(?!\w)")
    return pattern.sub(lambda m: corrections[m.group(0)], text)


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


_LINE_ARROW = re.compile(r"^([ \t]*)(?:→|->|L\)|L>|K>|↳)[ \t]*", re.MULTILINE)


def normalize_line_arrows(text: str, arrow: str) -> str:
    """Rewrite hooked-arrow misreadings at line starts to `arrow`. Empty arrow: no-op."""
    if not arrow:
        return text
    return _LINE_ARROW.sub(lambda m: m.group(1) + arrow + " ", text)
