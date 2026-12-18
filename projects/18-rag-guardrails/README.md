# Project 18 — RAG Guardrails: Refusing to Answer Outside the Indexed Corpus

**Milestone 29** on the program's `ROADMAP.md`: "Guardrails/safety checks
for RAG answers (e.g. refuse to answer outside the indexed corpus; tested
with in-domain and out-of-domain queries)."

---

## What this is, in plain language

Every RAG project so far in this repo (Milestones 19–28) answers whatever
question it's asked, using whatever chunks the vector store happened to
retrieve — even if none of those chunks are actually relevant. A vector
search always returns its *k* nearest neighbors, full stop; "nearest" isn't
the same as "actually close," so a question about something the corpus has
never heard of still gets back *some* chunks, and an answer generator can
still confidently stitch together an answer from them. That's a real
production safety problem: a user asking a RAG chatbot something off-topic
should get "I don't know that" instead of a fluent, wrong-sounding guess.

This project adds a **guardrail layer** in front of Milestone 19's
`RagPipeline` that can say "I don't have enough relevant information to
answer that" instead of guessing. It runs three independent checks on
every question, and only answers if *all three* pass:

1. **Retrieval confidence** — is the best-matching chunk actually similar
   enough to the question?
2. **Vocabulary overlap** — does the question even use words the indexed
   documents have ever seen?
3. **Answer grounded** — after generating, did the extractive generator
   actually find real sentences to pull from, or did it come up empty?

### The surprising part: similarity alone isn't enough

The obvious first guardrail is "refuse if the top similarity score is too
low." Testing that against real out-of-domain questions found a genuine
bug in how far that idea can be trusted here:

> `"What is the weather like in Tokyo today?"` — a question that shares
> **zero** real words with this repo's 5-document machine-learning corpus
> — scored a **0.9577 cosine similarity** against an unrelated chunk from
> the "What is Overfitting" document. That's the second-highest similarity
> score in this project's entire 31-query evaluation set.

The cause: this repo's embedder (Milestone 8, TF-IDF + SVD) represents an
out-of-vocabulary question as a near-zero vector, and after the embedder's
required L2-normalization step, a tiny, numerically noisy vector can point
in *any* direction — including one that happens to line up with some
unrelated chunk. By the time you have a single cosine-similarity number,
the information about *why* two vectors are close is already gone, so a
similarity threshold genuinely cannot tell "real semantic match" apart from
"embedding-space noise."

The fix is a second, independent signal that never touches the embedding
space: does the question's own vocabulary overlap with words the corpus's
TF-IDF vectorizer actually learned? "Tokyo," "weather," and "today" are not
in this corpus's vocabulary at all, so the vocabulary-overlap guardrail
catches exactly the case similarity-alone misses — while similarity-alone
still matters as defense-in-depth against a question that reuses real
corpus words in an unrelated combination.

---

## Architecture

```mermaid
flowchart TD
    Q[User question] --> R["RagPipeline.retrieve()\n(Milestone 19 → M17 vector store)"]
    R --> G1{"Guardrail 1:\nretrieval_confidence\ntop similarity >= 0.30?"}
    R --> G2{"Guardrail 2:\nvocabulary_overlap\n>=30% of content words\nin corpus vocabulary?"}
    G1 -- fail --> REFUSE["Refuse:\n\"I don't have enough\nrelevant information...\""]
    G2 -- fail --> REFUSE
    G1 -- pass --> GEN["ExtractiveAnswerGenerator.generate()\n(Milestone 18)"]
    G2 -- pass --> GEN
    GEN --> G3{"Guardrail 3:\nanswer_grounded\ngenerator found a real\nsentence to extract?"}
    G3 -- fail --> REFUSE
    G3 -- pass --> ANSWER["Answer + sources + citations"]

    style REFUSE fill:#5c2b29,stroke:#d9534f,color:#fff
    style ANSWER fill:#1f3d2b,stroke:#4caf50,color:#fff
```

Checks 1 and 2 run **before** generation (cheap, and no point generating an
answer that's about to be thrown away); check 3 runs after, as a second
line of defense if retrieval looked plausible but no sentence in the
retrieved text was actually relevant.

---

## Real evaluation, real numbers

`data/guardrail_eval_queries.py` pairs Milestone 17's own 16
hand-labeled **in-domain** questions (should be answered) with 15 new
**out-of-domain** questions about cooking, sports, geography, cars, pets,
fashion, music, and travel (should be refused). `scripts/
run_guardrail_eval.py` runs every one of the 31 questions through
`GuardrailedRagPipeline.ask()`, scores the refuse/answer decision as a
binary classification problem, and sweeps both thresholds to show the
trade-off is real, not cherry-picked. Full output:
`reports/guardrail_eval_report.json`.

**Each guardrail in isolation vs. combined** (at the chosen defaults,
`min_top_similarity=0.30`, `min_vocab_overlap_ratio=0.30`):

| Configuration | Out-of-domain refused (of 15) | In-domain wrongly refused (of 16) | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Similarity guardrail only | 10 | 0 | 1.00 | 0.667 | 0.80 |
| Vocabulary guardrail only | 14 | 0 | 1.00 | 0.933 | **0.966** |
| Both combined (default) | 14 | 0 | 1.00 | 0.933 | **0.966** |

On this eval set the vocabulary guardrail dominates (it alone catches
everything similarity does, plus the "weather in Tokyo" case similarity
misses), but similarity stays in as defense-in-depth: a question that
reuses real corpus vocabulary in a genuinely unrelated combination would
pass the vocabulary check but could still fail on similarity. Two settings
were tried before 0.30 for the vocabulary threshold, and the full
0.0–0.6-ratio / 0.0–0.6-similarity sweep (20 combinations) is in the JSON
report.

**Known limitation, reported honestly rather than hidden:** one
out-of-domain query — *"How do I train my new puppy to stop barking at the
mailman?"* — is wrongly answered at every threshold tried. It reuses three
real corpus words ("train," "new," "stop," each legitimately common in
ML writing about model *training*) at a high enough ratio to clear the
vocabulary guardrail, and its retrieved chunk similarity (0.838) also
clears the similarity guardrail. Raising the vocabulary threshold high
enough to catch it (ratio ≥ 0.6) costs 4 wrongly-refused in-domain
questions instead of 1 — a worse trade, confirmed by the threshold sweep,
not assumed. This is pinned down by its own regression test
(`test_known_limitation_puppy_query_is_the_only_documented_miss`) so it
stays a known, tracked limitation rather than a silent regression.

---

## Implementation guide

**Run the real evaluation:**
```bash
cd projects/18-rag-guardrails
python3 scripts/run_guardrail_eval.py
```

**Run the tests** (52 tests: unit tests per guardrail check, plus real
integration tests against all 16 in-domain + 15 out-of-domain queries):
```bash
cd projects/18-rag-guardrails
python3 -m pytest tests/ -v
```

**Use it in code:**
```python
from pipeline import RagPipeline          # Milestone 19
from guardrails import GuardrailedRagPipeline  # this project

rag = RagPipeline.build_default()
guarded = GuardrailedRagPipeline(rag)

result = guarded.ask("What is overfitting?")
print(result.refused, result.answer)

result = guarded.ask("What's the weather in Tokyo?")
print(result.refused)       # True
print(result.report.failed_checks)  # [vocabulary_overlap check]
```

**Key design decisions and trade-offs:**
- **Logical AND over three checks, not a blended score.** A single
  weighted score would hide *why* a question was refused; keeping checks
  separate (same philosophy as Milestone 20's retrieval-vs-generation
  split) means every refusal comes with a named, auditable reason.
- **Vocabulary access required extending Milestone 8's embedder.**
  `SentenceEmbedder` had no way to ask "what words do you actually know,"
  so a small `vocabulary()` method was added (with its own 3 new tests in
  that project's suite) rather than reaching into the private
  `TfidfVectorizer.vocabulary_` attribute from this project directly.
- **Pre- vs. post-generation checks are a real latency decision.** In a
  production system where generation is the expensive step (a real LLM
  call, not this repo's free local extractive generator), failing fast on
  retrieval confidence and vocabulary before ever calling the generator
  avoids paying for a generation that was always going to be refused.
- **Thresholds are corpus-specific, not universal constants.** `0.30` for
  both thresholds is what this 5-document corpus's real eval numbers
  support; a larger or different corpus would need its own threshold
  sweep, not a copy-pasted default — documented explicitly in
  `guardrails.py` so a future project reusing this module doesn't treat
  `0.30` as a law of nature.

---

## Interview prep

**Q: Why not just use the vector store's similarity score as your only
"is this in-domain" signal?**
A: I actually tried that first, and a real test query — "what's the
weather in Tokyo" — exposed why it's not reliable on its own. With a
TF-IDF+SVD embedder, an out-of-vocabulary query produces a near-zero input
vector, and after L2-normalization that noisy vector can land anywhere,
including suspiciously close to some unrelated chunk by pure geometry —
I measured a 0.9577 similarity score for a totally unrelated question.
Once I saw that, I added a second, independent signal — whether the
question's words were ever in the corpus's vocabulary at all — that
doesn't depend on the embedding space, so it can't fail for the same
reason. The lesson generalizes beyond TF-IDF: any embedding-based
similarity score can behave unpredictably outside the training
distribution, so production guardrails should combine at least one signal
that doesn't route through the embedding model at all.

**Q: How did you pick your thresholds, and how do you know they're not
arbitrary?**
A: I built a real labeled eval set — 16 questions I know should be
answered, 15 I know should be refused — and ran a threshold sweep across
both guardrails (5 similarity values × 8 vocabulary-ratio values), scoring
precision/recall/F1 for the refuse decision at each combination. The
numbers are in `reports/guardrail_eval_report.json`, not just asserted.
0.30 for the vocabulary ratio was the first value in that sweep to reach
the best F1 observed (0.966); I didn't just pick a round number and call
it done.

**Q: What happens when a guardrail fails — do you just return a generic
error?**
A: No — every refusal carries a `GuardrailReport` listing exactly which
check(s) failed and why (e.g. "1/4 content words recognized" with the
actual unknown words listed). That's deliberate: in a real system you'd
log this for observability, so if your refusal rate spikes you can tell
whether it's retrieval confidence collapsing (maybe your index is stale)
or vocabulary mismatch (maybe users are asking about a new topic you
haven't indexed yet) rather than just seeing "refused" with no further
signal.

**Q: Your evaluation says one out-of-domain question still gets answered.
Why didn't you just tune the threshold until it passed?**
A: Because the threshold sweep showed that would cost more than it's
worth — raising the vocabulary-overlap threshold high enough to catch that
one case (a dog-training question that happens to reuse the words "train"
and "stop," which are legitimate ML vocabulary) pushed 4 real in-domain
questions into being wrongly refused instead of 1. I'd rather ship a
guardrail with one honestly-documented, tested limitation than one that
looks perfect on a report but is actually tuned to overfit this specific
eval set at the cost of real users getting wrongly refused.

**Q: How would this look different with a real LLM instead of your
extractive generator?**
A: The pre-generation guardrails (retrieval confidence, vocabulary
overlap) would be identical — they only look at retrieval, not
generation. The post-generation grounding check would need to change: a
real LLM can paraphrase and synthesize, so "did the generator extract a
literal sentence" wouldn't apply. I'd replace it with something like
checking whether the LLM's answer's key claims are actually supported by
the retrieved context (a lightweight faithfulness/hallucination check),
which is exactly the generation-quality half Milestone 20's eval harness
already measures separately from retrieval quality.

**Q: Why three separate checks instead of one combined confidence score?**
A: Separate, named checks are much easier to debug and to reason about
independently. If I combined them into one weighted score and the system
started refusing too often, I'd have no idea whether retrieval degraded,
the corpus's vocabulary didn't cover a new topic, or generation started
failing — I'd have to go digging through internals. With three named
checks, the `GuardrailReport.failed_checks` list tells you immediately
which part of the system to look at.

---

## Files

- `src/guardrails.py` — the three guardrail checks, `GuardrailReport`,
  `GuardedAnswer`, and `GuardrailedRagPipeline`.
- `data/guardrail_eval_queries.py` — 16 in-domain (reused from Milestone
  17) + 15 new out-of-domain questions.
- `scripts/run_guardrail_eval.py` — real threshold sweep + ablation,
  writes `reports/guardrail_eval_report.json`.
- `tests/test_guardrails.py` — 52 tests: unit tests per guardrail check,
  plus real integration tests against all 31 eval queries.
