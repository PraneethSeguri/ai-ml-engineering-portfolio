"""Milestone 21: rebuilds Milestone 19's `RagPipeline.ask()` using real LCEL
(`|`-piped `Runnable`s) composition instead of one imperative Python method.

Both versions retrieve from the *same* Milestone 17 vector store and
generate with the *same* Milestone 18 extractive generator -- the only
thing this milestone changes is **how the retrieve-then-generate control
flow is expressed**, which is exactly what `README.md`'s "Trade-offs"
section compares.

Real LCEL shape this module builds, read left to right exactly as a real
LangChain user would write it:

    rag_chain = (
        RunnableParallel({"context": retriever, "question": RunnablePassthrough()})
        | RunnableLambda(_attach_prompt)
        | llm
    )

`_attach_prompt` is real, idiomatic LCEL glue (see `runnables.py`'s
docstring on why a `RunnableLambda` reshaping step between a
`RunnableParallel` fan-out and the next named step is completely normal,
not a workaround) -- it builds the human-readable filled `PromptTemplate`
string via `prompt.invoke(...)` for logging/display, the same `{context}` /
`{question}` prompt a real generative chat model would receive verbatim as
its only input, while *also* passing the structured `context` documents
through unchanged so this project's extractive backend can stay grounded in
real retrieved text (see `llm.py`'s docstring for why that extra structure
is necessary here and is documented as a deliberate, named deviation from a
pure string-only chat-model call).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"

for _p in (_THIS_PROJECT_ROOT / "src", _M07_ROOT / "src", _M08_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from chroma_store import ChromaLikeClient  # noqa: E402
from index_pipeline import (  # noqa: E402
    COLLECTION_NAME,
    DEFAULT_MAX_CHARS,
    DEFAULT_OVERLAP_SENTENCES,
    build_chunks,
    fit_embedder,
    populate_collection,
)
from llm import AIMessage, ExtractiveChatModel  # noqa: E402
from output_parsers import StrOutputParser  # noqa: E402
from prompts import PromptTemplate  # noqa: E402
from retrievers import DEFAULT_K, ChromaLikeRetriever, format_docs  # noqa: E402
from runnables import RunnableLambda, RunnableParallel, RunnablePassthrough  # noqa: E402

# The same empirically-tuned value Milestone 17's real sweep chose and
# Milestone 19 reused unchanged -- carried forward again, not re-guessed.
DEFAULT_N_COMPONENTS = 16

RAG_PROMPT_TEMPLATE = (
    "Answer the question using only the context below. Cite your sources.\n\n"
    "Context:\n{context}\n\nQuestion: {question}\nAnswer:"
)


@dataclass
class LangChainRagApp:
    """Bundles the built chain with the resources it needs closed/held open
    (the embedder, the open `ChromaLikeClient`), mirroring Milestone 19's
    `RagPipeline` dataclass-of-resources shape so the two projects' demo
    scripts and READMEs can be compared apples-to-apples. The actual
    request-handling logic, though, is the `rag_chain` LCEL pipeline, not a
    hand-written method on this class -- this class exists only to own
    lifecycle (building, closing), the one thing a declarative chain
    genuinely cannot express on its own."""

    rag_chain: object  # a real `Runnable` (RunnableSequence)
    retriever: ChromaLikeRetriever
    prompt: PromptTemplate
    client: ChromaLikeClient

    def ask(self, question: str) -> dict:
        """Convenience call for this project's own demo/tests: runs the real
        LCEL chain, then the real `StrOutputParser`, and returns a plain
        dict shaped like Milestone 19's `RagAnswer` so the two pipelines'
        outputs are directly comparable field-for-field."""
        message: AIMessage = self.rag_chain.invoke(question)
        answer_text = StrOutputParser().invoke(message)
        return {
            "question": question,
            "answer": answer_text,
            "sources": message.additional_kwargs.get("sources", []),
            "supporting_sentences": message.additional_kwargs.get("supporting_sentences", []),
            "grounded": message.additional_kwargs.get("grounded", True),
            "context_chunks": message.additional_kwargs.get("context_chunks", []),
        }

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> LangChainRagApp:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def _attach_prompt(fan_out: dict) -> dict:
    """Real, idiomatic LCEL glue: reshapes a `RunnableParallel` fan-out
    (`{"context": list[Document], "question": str}`) into the dict
    `ExtractiveChatModel.invoke()` expects, while also building (and
    discarding into a side value, not the main flow) the real filled
    `PromptTemplate` string -- so the actual prompt a generative chat model
    would receive is always available to print/log, the same as any real
    LCEL `RetrievalQA`-style chain."""
    prompt = PromptTemplate.from_template(RAG_PROMPT_TEMPLATE)
    filled_prompt = prompt.invoke(
        {"context": format_docs(fan_out["context"]), "question": fan_out["question"]}
    )
    return {
        "question": fan_out["question"],
        "context": fan_out["context"],
        "prompt": filled_prompt,
    }


def build_rag_chain(
    retriever: ChromaLikeRetriever,
    generator: ExtractiveAnswerGenerator,
) -> tuple[object, PromptTemplate]:
    """Builds the real LCEL `RunnableSequence` for this project, piped
    together with the real `|` operator exactly as a LangChain user would
    write it, not assembled via a list or a hidden builder function."""
    prompt = PromptTemplate.from_template(RAG_PROMPT_TEMPLATE)
    llm = ExtractiveChatModel(generator)

    rag_chain = (
        RunnableParallel({"context": retriever, "question": RunnablePassthrough()})
        | RunnableLambda(_attach_prompt)
        | llm
    )
    return rag_chain, prompt


def build_default(
    *,
    db_path: str = ":memory:",
    n_components: int = DEFAULT_N_COMPONENTS,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_sentences: int = DEFAULT_OVERLAP_SENTENCES,
    k: int = DEFAULT_K,
    max_sentences: int = 3,
    min_similarity: float = 0.08,
) -> LangChainRagApp:
    """The one real, documented "cold start" path -- mirrors Milestone 19's
    `RagPipeline.build_default()` field-for-field (same corpus, same
    chunking strategy and defaults, same empirically-tuned `n_components`,
    same generator defaults) so this milestone measures a real difference in
    *composition style*, not a difference caused by silently changing the
    underlying data or model."""
    if n_components < 1:
        raise ValueError("n_components must be >= 1")
    if k < 1:
        raise ValueError("k must be >= 1")

    chunks = build_chunks(max_chars=max_chars, overlap_sentences=overlap_sentences)
    if not chunks:
        raise RuntimeError("Milestone 16's built-in corpus produced zero chunks")

    embedder = fit_embedder(chunks, n_components=n_components)
    client = ChromaLikeClient(db_path)
    collection = populate_collection(client, chunks, embedder)

    retriever = ChromaLikeRetriever(collection, embedder, k=k)
    generator = ExtractiveAnswerGenerator(max_sentences=max_sentences, min_similarity=min_similarity)
    rag_chain, prompt = build_rag_chain(retriever, generator)

    return LangChainRagApp(rag_chain=rag_chain, retriever=retriever, prompt=prompt, client=client)


__all__ = [
    "COLLECTION_NAME",
    "DEFAULT_N_COMPONENTS",
    "RAG_PROMPT_TEMPLATE",
    "LangChainRagApp",
    "build_default",
    "build_rag_chain",
]
