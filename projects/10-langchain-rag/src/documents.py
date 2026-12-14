"""A real `langchain_core.documents.Document` reimplementation: the two-field
shape (`page_content`, `metadata`) every real LangChain retriever, loader,
and text splitter returns and passes between each other. Deliberately this
exact two-field shape and no more -- real LangChain's `Document` is this
simple, and conflating it with this repo's own, differently-shaped
Milestone 16 `Document` dataclass (`doc_id`, `title`, `text`, `source`) would
blur the actual point of this milestone, which is to show the real LangChain
*interface* wrapping this repo's existing, already-tested data.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Document:
    page_content: str
    metadata: dict = field(default_factory=dict)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        preview = self.page_content[:40].replace("\n", " ")
        return f"Document(page_content={preview!r}..., metadata={self.metadata!r})"


__all__ = ["Document"]
