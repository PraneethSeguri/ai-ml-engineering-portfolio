"""Chunking strategies for the document ingestion pipeline (Milestone 16).

Two strategies are implemented:

1. ``chunk_fixed_size`` — splits text into fixed-size character windows with
   configurable overlap. Simple, predictable, and a reasonable baseline, but
   can cut a sentence (or even a word) in half at a chunk boundary.
2. ``chunk_by_sentences`` — first splits text into sentences, then greedily
   packs whole sentences into chunks up to ``max_chars``, with a
   configurable number of trailing sentences repeated at the start of the
   next chunk as overlap. Never splits a sentence across two chunks.

Every chunk produced by either strategy carries metadata (source doc_id,
title, source, chunk_index, char offsets into the original document text)
so a chunk can always be traced back to exactly where it came from — this is
the "metadata preservation" this milestone's tests focus on, and it's also
exactly what a later RAG system needs to show a citation back to the source
document.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from loader import Document

# Matches a sentence terminator (., !, or ?) followed by whitespace (or end of
# string), with a lookbehind guard against the single most common false
# split this naive approach would otherwise make: a decimal number like
# "3.01s" or an abbreviation-free numeric list "1. 2. 3." Full natural
# language sentence segmentation is a project of its own (spaCy/nltk are not
# installed and not installable with no network access in this account, as
# documented in REFERENCES.md for earlier milestones) — this project's scope
# is chunking and metadata, so a regex good enough for this corpus's actual
# prose, with explicit tests on where it is and isn't correct, is the right
# bar, not a production-grade sentence tokenizer.
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)(?<=[.!?])\s+(?=[A-Z0-9])")


class ChunkConfigError(ValueError):
    """Raised for invalid chunking configuration (e.g. overlap >= size)."""


@dataclass(frozen=True)
class Chunk:
    """One chunk of a source document, with full provenance metadata."""

    chunk_id: str
    doc_id: str
    title: str
    source: str
    chunk_index: int
    text: str
    start_char: int
    end_char: int
    strategy: str
    metadata: dict = field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return len(self.text)


def _make_chunk_id(doc_id: str, chunk_index: int) -> str:
    return f"{doc_id}::chunk-{chunk_index:04d}"


def split_into_sentences(text: str) -> list[str]:
    """Split ``text`` into a list of non-empty, whitespace-trimmed sentences."""
    if not text.strip():
        return []
    raw_sentences = _SENTENCE_SPLIT_RE.split(text)
    return [s.strip() for s in raw_sentences if s.strip()]


def chunk_fixed_size(
    document: Document, chunk_size: int = 400, overlap: int = 80
) -> list[Chunk]:
    """Split ``document.text`` into fixed-size character windows.

    ``chunk_size`` is the maximum number of characters per chunk.
    ``overlap`` is how many trailing characters of one chunk are repeated at
    the start of the next chunk, to reduce the chance a sentence spanning a
    boundary loses all of its context. Raises :class:`ChunkConfigError` for
    nonsensical configuration rather than silently producing an infinite
    loop or empty-progress chunks.
    """
    if chunk_size <= 0:
        raise ChunkConfigError("chunk_size must be positive")
    if overlap < 0:
        raise ChunkConfigError("overlap must be non-negative")
    if overlap >= chunk_size:
        raise ChunkConfigError("overlap must be smaller than chunk_size")

    text = document.text
    step = chunk_size - overlap
    chunks: list[Chunk] = []
    start = 0
    chunk_index = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        chunk_text = text[start:end]
        chunks.append(
            Chunk(
                chunk_id=_make_chunk_id(document.doc_id, chunk_index),
                doc_id=document.doc_id,
                title=document.title,
                source=document.source,
                chunk_index=chunk_index,
                text=chunk_text,
                start_char=start,
                end_char=end,
                strategy="fixed_size",
                metadata={
                    "chunk_size_config": chunk_size,
                    "overlap_config": overlap,
                    "is_last_chunk": end >= text_len,
                },
            )
        )
        chunk_index += 1
        if end >= text_len:
            break
        start += step

    return chunks


def chunk_by_sentences(
    document: Document,
    max_chars: int = 400,
    overlap_sentences: int = 1,
) -> list[Chunk]:
    """Pack whole sentences of ``document.text`` into chunks up to ``max_chars``.

    Never splits a sentence across two chunks. If a single sentence is
    longer than ``max_chars`` on its own, it becomes its own (oversized)
    chunk rather than being truncated or broken mid-word, since silently
    losing text would violate the "metadata/content preservation" goal of
    this milestone. ``overlap_sentences`` trailing sentences from one chunk
    are repeated at the start of the next chunk, mirroring ``chunk_fixed_size``'s
    character overlap but at sentence granularity.
    """
    if max_chars <= 0:
        raise ChunkConfigError("max_chars must be positive")
    if overlap_sentences < 0:
        raise ChunkConfigError("overlap_sentences must be non-negative")

    text = document.text
    sentences = split_into_sentences(text)
    if not sentences:
        return []

    # Locate each sentence's real char offset in the original text so chunk
    # start/end offsets stay faithful to the source document, even though
    # splitting introduced new whitespace boundaries.
    sentence_spans: list[tuple[str, int, int]] = []
    search_start = 0
    for sentence in sentences:
        idx = text.index(sentence, search_start)
        sentence_spans.append((sentence, idx, idx + len(sentence)))
        search_start = idx + len(sentence)

    chunks: list[Chunk] = []
    chunk_index = 0
    i = 0
    n = len(sentence_spans)

    while i < n:
        current_sentences: list[tuple[str, int, int]] = []
        current_len = 0
        j = i
        while j < n:
            sentence, s_start, s_end = sentence_spans[j]
            addition = len(sentence) if not current_sentences else len(sentence) + 1
            if current_sentences and current_len + addition > max_chars:
                break
            current_sentences.append(sentence_spans[j])
            current_len += addition
            j += 1

        if not current_sentences:
            # A single sentence alone exceeds max_chars: keep it whole anyway.
            current_sentences = [sentence_spans[i]]
            j = i + 1

        chunk_start = current_sentences[0][1]
        chunk_end = current_sentences[-1][2]
        chunk_text = text[chunk_start:chunk_end]

        chunks.append(
            Chunk(
                chunk_id=_make_chunk_id(document.doc_id, chunk_index),
                doc_id=document.doc_id,
                title=document.title,
                source=document.source,
                chunk_index=chunk_index,
                text=chunk_text,
                start_char=chunk_start,
                end_char=chunk_end,
                strategy="sentence_aware",
                metadata={
                    "max_chars_config": max_chars,
                    "overlap_sentences_config": overlap_sentences,
                    "num_sentences": len(current_sentences),
                    "is_last_chunk": j >= n,
                    "oversized_single_sentence": len(current_sentences) == 1
                    and current_len > max_chars,
                },
            )
        )
        chunk_index += 1

        if j >= n:
            break
        # Advance, but step back by overlap_sentences so the next chunk
        # repeats the tail of this one (never re-including the whole chunk,
        # which would loop forever).
        next_i = j - min(overlap_sentences, len(current_sentences) - 1)
        i = max(next_i, i + 1)

    return chunks
