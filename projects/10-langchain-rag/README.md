# Milestone 21 — LangChain-shaped RAG rebuild (LCEL abstractions)

## What this is, in plain language

Milestone 19 built a working RAG (retrieval-augmented generation) pipeline
as one Python class, `RagPipeline`, with one method: `ask(question)`. That
method does its work the normal, imperative way — line by line: "embed the
question, then query the vector store, then hand the results to the
generator, then build the answer object."

This milestone rebuilds the *exact same* pipeline — same vector store, same
embedder, same answer generator, same corpus — but expresses the "retrieve,
then generate" logic the way **LangChain**, the most widely used real-world
framework for building LLM applications, actually expresses it: as small,
swappable, independently-testable pieces called **Runnables**, snapped
together with the `|` (pipe) operator into a **chain**, in LangChain's own
"LCEL" (LangChain Expression Language) style:

```python
rag_chain = (
    RunnableParallel({"context": retriever, "question": RunnablePassthrough()})
    | RunnableLambda(_attach_prompt)
    | llm
)
```

Read left to right, that line *is* the architecture: "fetch context and
keep the question, then build a prompt, then ask the model." A real
LangChain user reading this file would recognize every name and every
operator — `Runnable`, `RunnableParallel`, `RunnablePassthrough`,
`RunnableLambda`, `PromptTemplate`, `StrOutputParser`, `AIMessage`, the `|`
pipe — because they are the real public names from `langchain_core`, not
an invented pipeline API with LangChain-sounding labels.

## Toolchain finding, checked directly (same honesty discipline as every prior milestone)

```
$ python3 -c "import langchain"       -> ModuleNotFoundError
$ python3 -c "import langchain_core"  -> ModuleNotFoundError
$ pip install langchain               -> ERROR: pypi.org cannot be resolved
                                          (no network access from this
                                          account's Bash — the same root
                                          cause behind every prior
                                          milestone's substitution:
                                          Milestones 3, 5, 8-11, 13-14, 16-18)
```

Neither `langchain` nor `langchain_core` is installed, and this account's
network access still doesn't reach PyPI. Rather than *describe* what a real
LangChain rebuild would look like, this milestone **reimplements the real
public API shape from scratch** — the same class names, the same method
names (`invoke`, `batch`, `get_relevant_documents`, `from_template`,
`.content`), and the same operator overloads (`__or__`/`__ror__` for `|`) —
so the comparison this milestone asks for ("compare trade-offs vs. the
hand-rolled version") is a comparison against *real LCEL composition
mechanics*, not against a guess at what they might be.

## Architecture

```mermaid
flowchart TD
    Q["question: str"] --> RP["RunnableParallel<br/>{context, question}"]
    RP -->|"context branch"| RET["ChromaLikeRetriever<br/>(Runnable)"]
    RP -->|"question branch"| PASS["RunnablePassthrough"]
    RET -->|"list[Document]"| M17["Milestone 17<br/>ChromaLikeClient / Collection<br/>(SQLite-backed vector search)"]
    RET --> EMB["Milestone 8<br/>SentenceEmbedder.encode()"]
    RP --> ATTACH["RunnableLambda(_attach_prompt)<br/>builds PromptTemplate.invoke(...)<br/>+ keeps context docs"]
    ATTACH --> LLM["ExtractiveChatModel<br/>(Runnable, wraps Milestone 18<br/>ExtractiveAnswerGenerator)"]
    LLM -->|"AIMessage<br/>content + additional_kwargs"| PARSE["StrOutputParser"]
    PARSE --> ANSWER["final answer: str"]
    LLM -.->|"additional_kwargs:<br/>sources, grounded,<br/>context_chunks"| CITE["citations / grounding metadata"]

    style RET fill:#2563eb,color:#fff
    style LLM fill:#7c3aed,color:#fff
    style M17 fill:#059669,color:#fff
    style ATTACH fill:#d97706,color:#fff
```

Every box with a real Milestone number behind it (`M17`, `M8`, `M18`) is
**reused completely unchanged** from that milestone's own already-tested
code — this project adds a composition layer around them, not a second
implementation of retrieval or generation.

## Implementation guide

### Files

| File | Real LangChain concept it reimplements |
|---|---|
| `src/runnables.py` | `Runnable`, `RunnableSequence`, `RunnableLambda`, `RunnableParallel`, `RunnablePassthrough`, the `|` pipe operator and its dict/callable auto-coercion rules |
| `src/prompts.py` | `PromptTemplate.from_template()`, `.format()`, `.invoke()` → `StringPromptValue` |
| `src/documents.py` | `Document` (`page_content` + `metadata`) |
| `src/retrievers.py` | `BaseRetriever`-shaped `get_relevant_documents()` / `invoke()`, plus the real, extremely common `format_docs()` glue function every public LCEL RAG tutorial defines |
| `src/output_parsers.py` | `StrOutputParser` |
| `src/llm.py` | a `BaseChatModel`-shaped wrapper (`AIMessage` out, with `.content` and `.additional_kwargs`) around Milestone 18's real extractive generator |
| `src/chain.py` | assembles the real `rag_chain` with `|`, plus `build_default()` (mirrors Milestone 19's `RagPipeline.build_default()` field-for-field) |

### How to run it

```bash
cd projects/10-langchain-rag
python3 -m pytest tests/ -v              # 43/43 tests
python3 scripts/run_langchain_demo.py    # builds both pipelines, compares them, writes reports/
```

### Design decisions and trade-offs actually made

**1. Reimplementing the real interface, not inventing a new one.**
The whole point of "compare trade-offs vs. the hand-rolled version" is lost
if this project's "LangChain" code doesn't actually behave like LangChain.
So every public name and call shape here matches real `langchain_core` —
`Runnable.invoke()`, the `|` operator with real LCEL's dict/callable
auto-coercion rules, `PromptTemplate.from_template()`, `AIMessage.content`
/ `.additional_kwargs` — reimplemented from the real published API
documentation and source conventions, not guessed.

**2. A deliberately small, named subset of LCEL — not full parity.**
Real `langchain_core.runnables.Runnable` also supports streaming
(`.stream()`), async (`ainvoke`, `astream`), concurrent `.batch()`,
configurable retry/fallback bindings, and a much larger `Runnable`
ecosystem (`RunnableBranch`, `RunnableWithFallbacks`, `RunnableConfig`
propagation, etc.). None of that is reimplemented here. This project only
builds the subset a real, simple RAG chain actually needs:
`invoke`/`batch`, `|`, `RunnableParallel`, `RunnablePassthrough`,
`RunnableLambda`. This is a scope boundary stated honestly up front, the
same discipline Milestone 19 used when it left rate limiting to
Milestone 25 rather than silently shipping something thinner than it
implied.

**3. The `ExtractiveChatModel` needs more than a plain prompt string — and
that's a real, worth-noting limitation, not swept under the rug.**
A real generative chat model's `invoke()` takes *only* the final prompt
string (or chat messages) and knows nothing else — that's the entire point
of LCEL's `prompt | llm` pattern: the LLM is a pure string-in,
string/message-out function. Milestone 18 already established that no
installable local model and no reachable hosted LLM API exist in this
account, and chose instead to **extract and cite real sentences** from the
retrieved context rather than free-generate possibly-hallucinated text.
That extractive approach genuinely needs the *structured* retrieved
documents (to score and cite individual sentences), not just a flattened
prompt string. So `ExtractiveChatModel.invoke()` takes a dict
(`{"question", "context"}`) rather than a bare `PromptValue` — a deliberate,
named deviation from the purest form of `prompt | llm`, documented here
rather than silently hidden. A real hosted/generative model, if one becomes
available, would slot in as a second `Runnable` taking *just* the prompt
string, with citations instead assembled downstream from the retriever's
own `Document.metadata` (the way real LangChain's `create_retrieval_chain`
actually keeps retrieved documents available in its final output rather
than routing them through the LLM) — `src/llm.py`'s docstring spells this
out as the natural next step.

**4. Real idiomatic LCEL glue (`RunnableLambda` dict-reshaping), not a
workaround.** `_attach_prompt` in `src/chain.py` is a `RunnableLambda` that
reshapes a `RunnableParallel` fan-out before the next step. This is a
completely normal, extremely common pattern in real public LCEL code
(reshaping dicts between a parallel fan-out and the next named step) — not
something invented to patch around this project's extractive-backend
limitation above.

### Trade-offs: LCEL (this project) vs. the hand-rolled pipeline (Milestone 19)

| | Milestone 19 (`RagPipeline.ask()`) | Milestone 21 (LCEL `rag_chain`) |
|---|---|---|
| **How the flow is expressed** | One imperative Python method — read top to bottom to see the steps | A declarative pipe expression — the chain's *structure* (what runs in parallel vs. in sequence) is visible from the `\|` composition itself, without reading method bodies |
| **Swapping one piece** | Edit `RagPipeline.ask()`'s body directly | Replace one `Runnable` in the chain (e.g. swap `ExtractiveChatModel` for a future real generative model) without touching the rest — composition is the whole point of LCEL |
| **Debuggability** | A single stack trace through one method — easy to step through with a debugger, nothing "magic" | Each `Runnable`'s `invoke()` is independently testable and inspectable (this project's 43 tests exercise `runnables.py`, `prompts.py`, `retrievers.py`, and `llm.py` in total isolation from each other), but a bug can be one step deeper in an abstraction (which `Runnable` in the sequence produced a bad value) — this project's tests target exactly that seam |
| **Boilerplate for a *simple* pipeline** | Less — one class, one method, done | More — six small files instead of one `pipeline.py`, each with its own interface contract to hold |
| **Boilerplate for a *complex, branching* pipeline** | Would grow into nested conditionals and helper methods inside one class | Scales more gracefully — `RunnableParallel`/`RunnableBranch`-style composition is exactly what real LangChain is for once a pipeline has several real branches, retries, or fallback models |
| **Real measured result** | `grounded_in_relevant_doc_rate = 1.0000`, 16/16 real hand-labeled queries, total **0.022s** | `grounded_in_relevant_doc_rate = 1.0000`, same 16 queries, total **0.024s** |
| **Answer-for-answer agreement** | — | **16/16 identical** answers and sources to Milestone 19, verified by `scripts/run_langchain_demo.py` running both real pipelines back to back over the same real data |

**The honest takeaway:** for a pipeline this small (one retrieval step, one
generation step), the hand-rolled version is genuinely simpler to read and
has essentially no measurable performance cost either way — the ~2
millisecond difference across 16 queries is noise, not a real architectural
advantage for either side. LCEL's real payoff shows up as a pipeline grows
branches, needs swappable backends, or needs independent unit tests per
step without spinning up the whole pipeline — which is exactly the shape
Phase 3's agent/LangGraph milestones (31+) are headed toward, and why this
milestone builds that muscle now on a small, well-understood pipeline
rather than deferring it to a more complex one.

## Real test output

```
$ python3 -m pytest tests/ -v
43 passed in 1.54s
```

Coverage: 12 tests on the `Runnable`/LCEL mechanics themselves (piping,
dict/callable coercion, sequence flattening, `RunnableParallel` fan-out,
the real `TypeError` LangChain raises for an uncomposable right-hand side,
exception propagation through a chain), 6 on `PromptTemplate`, 3 on
`StrOutputParser`, 7 real end-to-end tests on `ChromaLikeRetriever` (real
Milestone 17 store + Milestone 8 embedder, no mocks), 5 on
`ExtractiveChatModel` (including a no-hallucination verbatim-substring
check and an honest "no relevant context" case), and 10 real end-to-end
tests on the full assembled `rag_chain` / `LangChainRagApp`, including a
`>=0.8` quality-bar test against Milestone 17's real 16 hand-labeled eval
queries (actual result: `1.0`) and a determinism check.

## Real repo-wide verification

```
$ bash scripts/check.sh -v
01-classical-ml-pipeline: tests          105 passed
02-embeddings-semantic-search: tests      12 passed
03-semantic-search-engine: tests          21 passed
04-aws-s3-storage-workflow: tests         47 passed
05-gcp-storage-workflow: tests            55 passed
06-document-ingestion-chunking: tests     35 passed
07-vector-db-chunks: tests                50 passed
08-local-llm-generation: tests            33 passed
09-rag-pipeline: tests                    39 passed
10-langchain-rag: tests                   43 passed
repo: secret scan                         clean
ci_check: all checks passed.
```

## Interview prep

**Q1: Walk me through what LangChain's LCEL (`|` pipe syntax) is actually
doing under the hood.**
> Every piece of an LCEL chain implements one interface, `Runnable`, with an
> `invoke(input) -> output` method. The `|` operator is just Python operator
> overloading — `a | b` calls `a.__or__(b)`, which wraps both sides in a
> `RunnableSequence` that calls `a.invoke()` and feeds its result into
> `b.invoke()`. A plain function on the right gets auto-wrapped in a
> `RunnableLambda`, and a plain dict gets auto-wrapped in a
> `RunnableParallel`, which runs every value in the dict against the same
> input and merges the results. I rebuilt all of that from scratch in
> `src/runnables.py` to see exactly how it works, since the real library
> wasn't installable in my environment — and the mechanics turned out to be
> genuinely simple: it's composable functions with one shared method name.

**Q2: Why did you build the "LLM" step to take a dict instead of just a
prompt string, when real LCEL chat models take a plain string or message
list?**
> Because my answer-generation backend is extractive, not generative — it
> finds and cites real sentences from the retrieved documents rather than
> free-generating text, since no installable local model or reachable
> hosted LLM API was available. A real generative chat model only needs the
> final prompt string. My extractive one needs the *structured* retrieved
> documents too, to score and cite individual sentences. I documented that
> as a deliberate, named deviation rather than hiding it — and noted that if
> a real generative model becomes available later, it would slot in cleanly
> as a second `Runnable` taking just the prompt string, with citations
> assembled downstream from the retriever's own metadata instead.

**Q3: What's the actual advantage of the declarative LCEL style over just
writing a regular Python method, for a RAG pipeline?**
> For a pipeline this small, honestly, not much — my own measured numbers
> show the hand-rolled Milestone 19 version and this LCEL version produce
> identical answers at essentially identical speed. The real advantage
> shows up as a pipeline grows: each `Runnable` is independently testable
> without building the whole pipeline, swapping one backend (say, a future
> real LLM replacing the extractive one) means replacing one `Runnable`
> without touching the rest, and the chain's *structure* — what runs in
> parallel vs. in sequence — is visible directly from the `|` expression
> rather than buried in a method body you have to read line by line.

**Q4: How did you verify your LCEL rebuild was actually correct, not just
superficially similar to the original pipeline?**
> I ran both pipelines — Milestone 19's hand-rolled one and this project's
> LCEL one — over the exact same 16 hand-labeled evaluation queries from
> Milestone 17, built from the same corpus with the same embedder settings,
> and diffed every answer and every citation. 16 out of 16 came back
> answer-for-answer identical. That's a stronger check than just comparing
> aggregate metrics, which could coincidentally match even if the two
> pipelines disagreed query by query.

**Q5: What's `RunnableParallel` for, and where did you actually use it?**
> It runs several `Runnable`s against the same input and merges their
> outputs into one dict. I used it as the very first step of my chain:
> `{"context": retriever, "question": RunnablePassthrough()}` — the
> retriever embeds the question and fetches relevant chunks, while
> `RunnablePassthrough` just hands the original question straight through
> unchanged, so both the retrieved context *and* the original question are
> available to build the next step's prompt. Without it, I'd lose access to
> the raw question the moment it got transformed into retrieved documents.

**Q6: You didn't reimplement everything LCEL does — what did you leave out
and why is that an honest choice rather than a gap?**
> Streaming, async execution, concurrent batching, retries/fallback
> bindings, and most of the broader `Runnable` ecosystem (`RunnableBranch`,
> config propagation, etc.) — real LangChain's full surface is much bigger
> than what a simple RAG chain needs. I built exactly the subset this
> project's chain actually uses and said so explicitly in the README,
> rather than letting the project imply more LangChain-API coverage than it
> really has. That's the same scope-boundary discipline the rest of this
> program has used — stating what's deliberately out of scope instead of
> quietly shipping something thinner than it looks.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. Open `reports/langchain_rag_report.json` and confirm `identical_answer_count`
   is `16` (matching `n_eval_queries`). Pick one query and trace, by hand,
   how its `cited_doc_ids` ended up matching its `relevant_doc_ids`.
2. In `src/chain.py`, find the `_attach_prompt` function. Explain in your
   own words why it needs to pass through *both* the filled prompt string
   *and* the raw `context` documents, instead of just the prompt string.
3. In `src/runnables.py`, find `RunnableParallel.invoke()`. Add a `print()`
   inside it temporarily, re-run `python3 scripts/run_langchain_demo.py`,
   and watch it fire once per query — confirm you understand why it's
   called exactly once per `rag_chain.invoke()` call, not once per branch.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
