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
