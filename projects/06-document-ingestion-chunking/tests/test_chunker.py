import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))

from chunker import (  # noqa: E402
    ChunkConfigError,
    chunk_by_sentences,
    chunk_fixed_size,
    split_into_sentences,
)
from loader import Document, load_builtin_corpus  # noqa: E402


def _doc(text: str, doc_id: str = "d1", title: str = "T", source: str = "test") -> Document:
    return Document(doc_id=doc_id, title=title, source=source, text=text)


# --------------------------------------------------------------------------
# chunk_fixed_size: boundary correctness
# --------------------------------------------------------------------------


def test_fixed_size_rejects_invalid_config():
    doc = _doc("hello world")
    with pytest.raises(ChunkConfigError):
        chunk_fixed_size(doc, chunk_size=0, overlap=0)
    with pytest.raises(ChunkConfigError):
        chunk_fixed_size(doc, chunk_size=10, overlap=-1)
    with pytest.raises(ChunkConfigError):
        chunk_fixed_size(doc, chunk_size=10, overlap=10)  # overlap == chunk_size
    with pytest.raises(ChunkConfigError):
        chunk_fixed_size(doc, chunk_size=10, overlap=20)  # overlap > chunk_size


def test_fixed_size_single_chunk_when_text_fits():
    doc = _doc("short text")
    chunks = chunk_fixed_size(doc, chunk_size=100, overlap=10)
    assert len(chunks) == 1
    assert chunks[0].text == "short text"
    assert chunks[0].start_char == 0
    assert chunks[0].end_char == len("short text")
    assert chunks[0].metadata["is_last_chunk"] is True


def test_fixed_size_no_chunk_exceeds_configured_size():
    text = "x" * 1000
    doc = _doc(text)
    chunks = chunk_fixed_size(doc, chunk_size=97, overlap=13)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c.text) <= 97


def test_fixed_size_offsets_reconstruct_exact_substrings():
    text = "abcdefghijklmnopqrstuvwxyz" * 10
    doc = _doc(text)
    chunks = chunk_fixed_size(doc, chunk_size=37, overlap=5)
    for c in chunks:
        assert doc.text[c.start_char : c.end_char] == c.text
        assert c.end_char - c.start_char == len(c.text)


def test_fixed_size_covers_entire_text_with_overlap():
    """Every character of the original text must appear in at least one chunk."""
    text = "0123456789" * 15
    doc = _doc(text)
    chunks = chunk_fixed_size(doc, chunk_size=23, overlap=7)
    covered = [False] * len(text)
    for c in chunks:
        for i in range(c.start_char, c.end_char):
            covered[i] = True
    assert all(covered), "every character of the source text must be covered"


def test_fixed_size_consecutive_chunks_actually_overlap():
    text = "A" * 50 + "B" * 50
    doc = _doc(text)
    overlap = 10
    chunks = chunk_fixed_size(doc, chunk_size=30, overlap=overlap)
    for prev, curr in zip(chunks, chunks[1:]):
        # the overlap region (end of prev that re-appears at start of curr)
        assert curr.start_char == prev.end_char - overlap


def test_fixed_size_chunk_index_is_monotonic_from_zero():
    doc = _doc("y" * 500)
    chunks = chunk_fixed_size(doc, chunk_size=40, overlap=5)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_fixed_size_terminates_for_tiny_step():
    """Regression guard: overlap close to chunk_size must still terminate
    and make forward progress every iteration (no infinite loop)."""
    doc = _doc("z" * 200)
    chunks = chunk_fixed_size(doc, chunk_size=10, overlap=9)
    assert len(chunks) > 0
    assert len(chunks) < 1000  # sanity bound, not just "didn't hang"


# --------------------------------------------------------------------------
# chunk_fixed_size / chunk_by_sentences: metadata preservation
# --------------------------------------------------------------------------


def test_fixed_size_metadata_preserves_source_doc_fields():
    doc = _doc("some sentence here. " * 20, doc_id="doc-xyz", title="My Title", source="my-src")
    chunks = chunk_fixed_size(doc, chunk_size=50, overlap=10)
    assert len(chunks) > 1
    for c in chunks:
        assert c.doc_id == "doc-xyz"
        assert c.title == "My Title"
        assert c.source == "my-src"
        assert c.strategy == "fixed_size"


def test_fixed_size_chunk_ids_are_unique_and_traceable():
    doc = _doc("content " * 100, doc_id="doc-9")
    chunks = chunk_fixed_size(doc, chunk_size=60, overlap=15)
    chunk_ids = [c.chunk_id for c in chunks]
    assert len(chunk_ids) == len(set(chunk_ids)), "chunk_ids must be unique"
    assert all(cid.startswith("doc-9::chunk-") for cid in chunk_ids)


# --------------------------------------------------------------------------
# split_into_sentences
# --------------------------------------------------------------------------


def test_split_into_sentences_basic():
    text = "This is one sentence. This is another! Is this a third?"
    sentences = split_into_sentences(text)
    assert sentences == [
        "This is one sentence.",
        "This is another!",
        "Is this a third?",
    ]


def test_split_into_sentences_empty_text():
    assert split_into_sentences("") == []
    assert split_into_sentences("   ") == []


def test_split_into_sentences_does_not_split_on_decimal_numbers():
    text = "The test finished in 3.01 seconds. All tests passed."
    sentences = split_into_sentences(text)
    assert sentences == ["The test finished in 3.01 seconds.", "All tests passed."]


# --------------------------------------------------------------------------
# chunk_by_sentences: boundary correctness (never splits a sentence)
# --------------------------------------------------------------------------


def test_sentence_chunk_rejects_invalid_config():
    doc = _doc("A sentence. Another sentence.")
    with pytest.raises(ChunkConfigError):
        chunk_by_sentences(doc, max_chars=0)
    with pytest.raises(ChunkConfigError):
        chunk_by_sentences(doc, max_chars=100, overlap_sentences=-1)


def test_sentence_chunk_never_splits_a_sentence():
    text = (
        "Short sentence one. A slightly longer second sentence here. "
        "Third sentence is also present. Fourth and final sentence now."
    )
    doc = _doc(text)
    sentences = split_into_sentences(text)
    chunks = chunk_by_sentences(doc, max_chars=70, overlap_sentences=0)
    # Every sentence must appear whole (verbatim) inside at least one chunk.
    for sentence in sentences:
        assert any(sentence in c.text for c in chunks), f"sentence lost or split: {sentence!r}"


def test_sentence_chunk_respects_max_chars_when_sentences_fit():
    text = " ".join([f"Sentence number {i} is right here." for i in range(20)])
    doc = _doc(text)
    chunks = chunk_by_sentences(doc, max_chars=100, overlap_sentences=0)
    for c in chunks:
        # allow exactly one sentence to exceed if unavoidable (oversized flag)
        if not c.metadata["oversized_single_sentence"]:
            assert len(c.text) <= 100


def test_sentence_chunk_keeps_oversized_single_sentence_whole():
    long_sentence = "word " * 200 + "sentencefinal."
    doc = _doc(long_sentence)
    chunks = chunk_by_sentences(doc, max_chars=50, overlap_sentences=0)
    assert len(chunks) == 1
    assert chunks[0].text.strip() == long_sentence.strip()
    assert chunks[0].metadata["oversized_single_sentence"] is True


def test_sentence_chunk_offsets_match_original_text():
    text = (
        "Alpha sentence is first. Beta sentence is second. "
        "Gamma sentence is third. Delta sentence is fourth and last."
    )
    doc = _doc(text)
    chunks = chunk_by_sentences(doc, max_chars=60, overlap_sentences=0)
    for c in chunks:
        assert doc.text[c.start_char : c.end_char] == c.text


def test_sentence_chunk_overlap_repeats_trailing_sentences():
    sentences_text = [f"Sentence {i} content words here." for i in range(10)]
    text = " ".join(sentences_text)
    doc = _doc(text)
    chunks = chunk_by_sentences(doc, max_chars=70, overlap_sentences=1)
    assert len(chunks) > 1
    for prev, curr in zip(chunks, chunks[1:]):
        prev_sentences = split_into_sentences(prev.text)
        curr_sentences = split_into_sentences(curr.text)
        # last sentence of prev chunk should reappear as first of next chunk
        assert prev_sentences[-1] == curr_sentences[0]


def test_sentence_chunk_no_overlap_means_no_repeated_sentences():
    sentences_text = [f"Sentence {i} content words here." for i in range(10)]
    text = " ".join(sentences_text)
    doc = _doc(text)
    chunks = chunk_by_sentences(doc, max_chars=70, overlap_sentences=0)
    seen = set()
    for c in chunks:
        for sentence in split_into_sentences(c.text):
            assert sentence not in seen, "sentence repeated despite zero overlap"
            seen.add(sentence)


def test_sentence_chunk_metadata_preserves_source_doc_fields():
    text = "First. Second. Third. Fourth."
    doc = _doc(text, doc_id="doc-abc", title="Sentence Title", source="sentence-src")
    chunks = chunk_by_sentences(doc, max_chars=15, overlap_sentences=0)
    for c in chunks:
        assert c.doc_id == "doc-abc"
        assert c.title == "Sentence Title"
        assert c.source == "sentence-src"
        assert c.strategy == "sentence_aware"


# --------------------------------------------------------------------------
# End-to-end over the real built-in corpus
# --------------------------------------------------------------------------


def test_both_strategies_cover_full_builtin_corpus_without_losing_docs():
    docs = load_builtin_corpus()
    for doc in docs:
        fixed_chunks = chunk_fixed_size(doc, chunk_size=400, overlap=80)
        sentence_chunks = chunk_by_sentences(doc, max_chars=400, overlap_sentences=1)
        assert len(fixed_chunks) >= 1
        assert len(sentence_chunks) >= 1
        for c in fixed_chunks + sentence_chunks:
            assert c.doc_id == doc.doc_id
            assert c.title == doc.title
            assert len(c.text) > 0


def test_chunk_index_resets_per_document():
    docs = load_builtin_corpus()
    for doc in docs:
        chunks = chunk_fixed_size(doc, chunk_size=150, overlap=20)
        assert chunks[0].chunk_index == 0
