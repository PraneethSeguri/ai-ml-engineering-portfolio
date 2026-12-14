# Learning Verification

This file tracks which skills/concepts have been **hands-on verified by the human owner**
— i.e. the owner actually did the exercise and reported back — as distinct from work
Claude built autonomously. Claude's own autonomous work is real and tested (see
PROGRESS.md for test output), but it does not count as the owner's personal learning
until the owner has engaged with it directly.

| Date | Skill/Concept | Verified by owner? | Notes |
|------|---------------|---------------------|-------|
| 2026-12-04 | (program restarted) | N/A | No entries yet — nothing to carry forward. |
| 2026-12-11 | Milestone 16: chunking strategies & boundary trade-offs | Not yet | Hands-on assignment posted in chat and in `projects/06-document-ingestion-chunking/README.md` ("Hands-on assignment for you"); awaiting the owner's findings on chunk-count comparison, the oversized-sentence test edge case, and the real 80-char overlap check before this row can be marked verified. |
| 2026-12-11 | Milestone 17: vector DB retrieval relevance & cosine distance | Not yet | Hands-on assignment posted in chat and in `projects/07-vector-db-chunks/README.md` ("Hands-on assignment for you"); awaiting the owner's findings on the one missed top-1 query, why the cross-cutting multi-document eval query matters for recall@k, and the cosine-distance-of-opposite-vectors reasoning before this row can be marked verified. |
| 2026-12-12 | Milestone 18: local n-gram LM mechanics & extractive RAG grounding | Not yet | Hands-on assignment posted in chat and in `projects/08-local-llm-generation/README.md` ("Hands-on assignment for you"); awaiting the owner's findings on temperature's effect on sampling, tracing the stupid-backoff chain for an unseen context by hand, and why `grounded_and_relevant` only requires overlap (not an exact match) with the hand-labeled relevant set before this row can be marked verified. |
| 2026-12-12 | Milestone 19: end-to-end RAG pipeline & API request validation | Not yet | Hands-on assignment posted in chat and in `projects/09-rag-pipeline/README.md` ("Hands-on assignment for Milestone 19"); awaiting the owner's findings on inspecting a real per-query answer in the generated report, predicting which test fails if `MAX_QUESTION_LENGTH` is drastically lowered, and trying the live API with an out-of-corpus question before this row can be marked verified. |
| 2026-12-13 | Milestone 20: RAG evaluation harness, citation precision/recall & groundedness | Not yet | Hands-on assignment posted in chat and in `projects/09-rag-pipeline/README.md` ("Hands-on assignment for Milestone 20"); awaiting the owner's findings on the real query with the lowest citation precision and why the extra document got cited, why the harness independently re-checks groundedness rather than trusting the generator's own flag, and how citation precision/recall respond to a deliberately ambiguous query before this row can be marked verified. |
| 2026-12-13 | Milestone 21: LangChain LCEL mechanics (Runnable, `\|` pipe composition, RunnableParallel) | Not yet | Hands-on assignment posted in chat and in `projects/10-langchain-rag/README.md` ("Hands-on assignment for you"); awaiting the owner's findings on tracing one query's citation match in `reports/langchain_rag_report.json`, explaining why `_attach_prompt` passes through both the filled prompt string and the raw context documents, and confirming `RunnableParallel.invoke()` fires once per `rag_chain.invoke()` call before this row can be marked verified. |

| 2026-12-14 | Milestone 22: structured-output contract testing across prompt variants (schema validation, robust JSON extraction strategies) | Not yet | Hands-on assignment posted in chat and in `projects/11-prompt-engineering-testing/README.md` ("Hands-on assignment for you"); awaiting the owner's findings on why `loose_natural_language`'s rendered text has no JSON object, which test fails if the `fenced` extraction strategy is disabled, and their prediction (then verification) of a hypothetical YAML-output variant's parse rate before this row can be marked verified. |

Each daily task should append a row only when there is real evidence the owner did the
assignment (a message from them, a question that shows they engaged, etc.) — never mark
a row verified based on Claude's own work alone.
