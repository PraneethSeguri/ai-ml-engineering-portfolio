"""Document loading/ingestion.

Responsible for turning raw (doc_id, title, source, text) records — whether
from the small built-in corpus in ``data/corpus.py`` or from real ``.txt``
files on disk — into a normalized ``Document`` representation the chunker can
consume. Keeping this as its own stage (separate from chunking) mirrors the
Project 01 pattern of small, independently-testable pipeline stages
(data -> features -> train -> evaluate) rather than one monolithic script.
"""
from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass, field


class DocumentValidationError(ValueError):
    """Raised when a raw document record is missing required fields or empty."""


@dataclass(frozen=True)
class Document:
    """A single ingested, normalized document ready for chunking."""

    doc_id: str
    title: str
    source: str
    text: str
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.doc_id or not self.doc_id.strip():
            raise DocumentValidationError("doc_id must be a non-empty string")
        if not self.text or not self.text.strip():
            raise DocumentValidationError(
                f"document {self.doc_id!r} has empty text after normalization"
            )


def _normalize_text(text: str) -> str:
    """Normalize whitespace and unicode so chunk-boundary math is stable.

    - Unicode NFC normalization (so visually-identical characters with
      different byte representations don't silently produce different
      chunk lengths between runs/platforms).
    - CRLF/CR -> LF line endings.
    - Trailing whitespace on each line stripped (but *not* collapsed
      internal whitespace, since that would corrupt offsets used later for
      "does this chunk's text actually match a substring of the original").
    """
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    normalized = "\n".join(lines).strip()
    return normalized


def load_from_records(records: list[dict]) -> list[Document]:
    """Build :class:`Document` objects from a list of raw dict records.

    Each record must have ``doc_id``, ``title``, ``source``, and ``text``
    keys (this is the shape used by ``data/corpus.py``'s ``CORPUS`` list).
    Raises :class:`DocumentValidationError` on a malformed or empty record
    instead of silently skipping it, so a bad input is caught at ingestion
    time rather than surfacing as a confusing downstream chunking bug.
    """
    documents: list[Document] = []
    seen_ids: set[str] = set()
    for i, record in enumerate(records):
        missing = [k for k in ("doc_id", "title", "source", "text") if k not in record]
        if missing:
            raise DocumentValidationError(
                f"record at index {i} is missing required field(s): {missing}"
            )
        doc_id = record["doc_id"]
        if doc_id in seen_ids:
            raise DocumentValidationError(f"duplicate doc_id encountered: {doc_id!r}")
        seen_ids.add(doc_id)
        normalized_text = _normalize_text(record["text"])
        documents.append(
            Document(
                doc_id=doc_id,
                title=record["title"],
                source=record["source"],
                text=normalized_text,
                metadata={
                    "char_count": len(normalized_text),
                    "original_char_count": len(record["text"]),
                },
            )
        )
    return documents


def load_from_directory(directory: str, source: str = "local-file") -> list[Document]:
    """Load every ``.txt`` file in ``directory`` as one :class:`Document`.

    The filename (without extension) becomes both ``doc_id`` and ``title``.
    Files are read sorted by name so ingestion order is deterministic across
    runs and platforms, which the determinism test below relies on.
    """
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"not a directory: {directory}")

    records: list[dict] = []
    for filename in sorted(os.listdir(directory)):
        if not filename.endswith(".txt"):
            continue
        path = os.path.join(directory, filename)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        doc_id = os.path.splitext(filename)[0]
        records.append(
            {"doc_id": doc_id, "title": doc_id, "source": source, "text": text}
        )
    return load_from_records(records)


def load_builtin_corpus() -> list[Document]:
    """Convenience loader for this project's small built-in free corpus."""
    from corpus import CORPUS  # noqa: PLC0415 -- lazy import, mirrors sys.path convention

    return load_from_records(CORPUS)
