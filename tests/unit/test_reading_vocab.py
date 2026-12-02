import unicodedata

from supynote.reading.vocab import count_terms, load_vocab


def test_load_vocab_skips_blanks_and_comments(tmp_path):
    f = tmp_path / "vocab.txt"
    f.write_text("# people\nAda Lovelace\n\n  New York  \nCafé de Flore\n")
    assert load_vocab(f) == ["Ada Lovelace", "New York", "Café de Flore"]


def test_load_vocab_missing_file_is_empty(tmp_path):
    assert load_vocab(tmp_path / "nope.txt") == []


def test_count_terms_distinct_case_and_accents():
    vocab = ["Ada Lovelace", "New York", "Café de Flore", "Ada"]
    text = "met ada lovelace in NEW YORK, then café de flore. Ada again."
    assert count_terms(text, vocab) == 4


def test_count_terms_needs_word_boundaries():
    assert count_terms("Adaptive York-ish", ["Ada", "York"]) == 1


def test_count_terms_nfd_input_matches_nfc_vocab():
    text = unicodedata.normalize("NFD", "Café de Flore")
    assert count_terms(text, ["Café de Flore"]) == 1


def test_corrections_syntax_keeps_term_and_builds_map(tmp_path):
    from supynote.reading.vocab import load_corrections

    f = tmp_path / "vocab.txt"
    f.write_text("# people\nAda <- Aba, Adda\nNew York<-Newyork\n\nBob\n")
    assert load_vocab(f) == ["Ada", "New York", "Bob"]
    assert load_corrections(f) == {"Aba": "Ada", "Adda": "Ada", "Newyork": "New York"}


def test_load_corrections_missing_file_is_empty(tmp_path):
    from supynote.reading.vocab import load_corrections

    assert load_corrections(tmp_path / "nope.txt") == {}


def test_apply_corrections_whole_word_and_case_sensitive():
    from supynote.reading.vocab import apply_corrections

    c = {"Aba": "Ada", "Adda": "Ada"}
    assert apply_corrections("Aba met Adda. Abacus, aba.", c) == "Ada met Ada. Abacus, aba."


def test_apply_corrections_longest_first_and_empty():
    from supynote.reading.vocab import apply_corrections

    assert apply_corrections("New Yrk City", {"New Yrk": "New York", "New": "Old"}) == "New York City"
    assert apply_corrections("same", {}) == "same"


def test_normalize_line_arrows_variants_with_and_without_indent():
    from supynote.reading.vocab import normalize_line_arrows

    for tok in ["→", "->", "L)", "L>", "K>", "↳"]:
        assert normalize_line_arrows(f"{tok} call Ada", "↳") == "↳ call Ada"
        assert normalize_line_arrows(f"  {tok}call Ada", "↳") == "  ↳ call Ada"
    assert normalize_line_arrows("a\n-> b\n  L> c", "↳") == "a\n↳ b\n  ↳ c"


def test_normalize_line_arrows_leaves_mid_line_and_words_alone():
    from supynote.reading.vocab import normalize_line_arrows

    for text in ["a -> b", "x → y", "L Paris", "K2", "Kate", "Lyon", "- milk", "-milk", "  - milk", "a\n- b\n  -c"]:
        assert normalize_line_arrows(text, "↳") == text


def test_normalize_line_arrows_empty_arrow_is_noop():
    from supynote.reading.vocab import normalize_line_arrows

    assert normalize_line_arrows("-> a", "") == "-> a"
