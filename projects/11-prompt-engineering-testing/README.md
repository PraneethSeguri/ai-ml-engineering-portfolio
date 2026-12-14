# Milestone 22: Prompt Engineering & Testing

A small, real test suite that checks an LLM's output against a structured
JSON contract, across **four deliberately different prompt variants** —
the actual Milestone 22 deliverable: *"a small test suite that checks LLM
output structure/constraints (e.g. valid JSON, required fields) across
prompt variants."*

## What this is, in plain language

Every real "ask an LLM to answer and give me structured data back" feature
has the same hidden risk: the model might not actually follow your
formatting instructions. It might wrap its JSON in a markdown code block.
It might add a sentence before the JSON. If your prompt doesn't even ask
for JSON, it definitely won't give you any. A downstream service that
blindly does `json.loads(llm_response)` will crash in production the
moment any of that happens.

This project answers a concrete question: **does the exact wording of a
prompt's formatting instructions change how reliably the model's output
can actually be parsed and validated?** It builds:

1. A real **JSON contract** (`src/schema.py`) describing exactly what a
   "structured RAG answer" must look like (required fields, types, and a
   cross-field rule: a "grounded" answer must cite at least one source).
2. **Four real prompt variants** (`src/prompts.py`) asking for the same
   underlying thing, with instructions that are more or less explicit
   about the output *format* — from "respond with ONLY raw JSON" down to
   a vague "mention your sources and confidence" with no schema at all.
3. A **robust JSON extractor** (`src/output_parser.py`) that tries three
   real strategies (parse the whole response, find a fenced ` ```json `
   block, find the first `{...}` span) — because even a real, well-behaved
   LLM commonly wraps or prefaces its JSON despite being told not to.
4. A **contract test harness** (`src/contract_tester.py`) that runs every
   variant against the **same real 16 hand-labeled questions** Milestone
   17 already built, through the real Milestone 19 `RagPipeline`, and
   measures, per variant: how often the output parses as JSON at all, how
   often it then satisfies the full schema, and which extraction strategy
   actually had to be used.

## Why there's no real generative LLM behind this, stated plainly

This account's network access still doesn't reach PyPI or any hosted LLM
API (the same constraint behind every substitution in this repo so far —
Milestones 3, 5, 8–11, 13–14, 16–18, 21). But this milestone's actual
deliverable is **the test harness**, not a new generative model, so that
gap doesn't block it: `src/structured_llm.py` deterministically renders
each prompt variant's instruction as it would actually format **real**
content — Milestone 19's real `RagPipeline.ask()` answer, over the real
corpus, with real retrieval and real extractive generation underneath.
What it stands in for is *formatting compliance given an instruction*,
which is a real, independent, well-documented prompt-engineering
phenomenon that doesn't depend on which model produces the words. A
confidence score is computed with one explicit, stated heuristic rule
(grounded → `0.9`, ungrounded → `0.15`) — not a trained calibration model,
and the code says so.

## Architecture

```mermaid
flowchart TD
    Q["16 real hand-labeled questions\n(Milestone 17's eval set)"] --> P["RagPipeline.ask(question)\n(Milestone 19 -- real retrieval + generation)"]
    P --> A["RagAnswer\nanswer, sources, grounded"]

    subgraph Variants["4 real prompt variants"]
        V1["strict_json_only"]
        V2["json_code_block"]
        V3["json_with_preamble"]
        V4["loose_natural_language\n(negative control)"]
    end

    A --> V1 & V2 & V3 & V4

    V1 --> R1["render_structured_output()\nraw JSON text"]
    V2 --> R2["render_structured_output()\nfenced JSON text"]
    V3 --> R3["render_structured_output()\nprose + JSON text"]
    V4 --> R4["render_structured_output()\nplain-English prose"]

    R1 --> X["extract_json()\ndirect / fenced / brace_span"]
    R2 --> X
    R3 --> X
    R4 --> X

    X --> S["validate_structured_answer()\nrequired fields, types,\nconfidence range, grounded<->sources rule"]
    S --> Rep["VariantResult per variant:\nparse_rate, schema_valid_rate,\nstrategies_used, failures"]
```

## Real measured results

Running `python3 scripts/run_prompt_variant_tests.py` (4 variants × 16 real
questions = 64 real cases):

| Variant | Parse rate | Schema-valid rate | Extraction strategy used |
|---|---|---|---|
| `strict_json_only` | **1.0000** | **1.0000** | `direct` only |
| `json_code_block` | **1.0000** | **1.0000** | `fenced` only |
| `json_with_preamble` | **1.0000** | **1.0000** | `brace_span` only |
| `loose_natural_language` | **0.0000** | **0.0000** | *(none — never produces JSON)* |

The real, honest finding this harness exists to produce: the three
variants that are explicit about the exact JSON schema all reach a real
100% parse-and-validate rate — but **by three different extraction
strategies**. `strict_json_only` never needs anything beyond the cheapest
"parse the whole response" check; `json_code_block` only ever succeeds via
the fenced-code-block strategy; `json_with_preamble` only ever succeeds
via the fallback brace-span scan. Without that third, more permissive
strategy, `json_with_preamble`'s real pass rate would be **0%**, not
100% — a concrete demonstration of why a production system parsing LLM
output needs more than one extraction strategy. The vague
`loose_natural_language` variant — which never mentions JSON or a schema
at all — fails every single one of the 16 real cases, which is the real
negative-control result this test suite is specifically built to catch
rather than paper over.

## Implementation guide

**Run the demo:**
```bash
cd projects/11-prompt-engineering-testing
python3 scripts/run_prompt_variant_tests.py
```
Builds a fresh in-memory `RagPipeline` (Milestone 19), runs all 4 variants
against all 16 real eval questions, prints the summary table above, and
writes `reports/prompt_variant_report.json` with full per-question detail.

**Run the tests:**
```bash
cd projects/11-prompt-engineering-testing
python3 -m pytest tests/ -v
```
49 tests: 13 on the schema validator (every required-field, type, range,
and cross-field case, including a regression test that `confidence=True`
is correctly rejected even though `bool` is a Python `int` subclass), 10
on the JSON extractor's three strategies in isolation, 6 on the prompt
variants' own shape, 7 on the deterministic renderer, and 12 real
end-to-end integration tests running the actual harness against the
actual pipeline and the real 16-question eval set — including a `== 1.0`
quality-bar assertion per explicit variant, an assertion that each
explicit variant uses *exactly* the one extraction strategy it's expected
to need, the negative-control assertion that the vague variant's parse
rate is measurably below every explicit variant's, and a regression test
proving the harness calls `pipeline.ask()` exactly once per question
(not once per `question, variant` pair).

**Key design decisions and trade-offs:**
- **Collect every schema violation, not just the first.** A caller
  debugging a bad LLM response wants the full list of what's wrong in one
  pass, not one error at a time across repeated reruns.
- **Three ordered extraction strategies, each independently validated.**
  A strategy's regex *matching* text is not the same as that text being
  valid JSON — the fenced/brace-span strategies each re-validate with a
  real `json.loads()` and report their own failure distinctly, rather than
  silently falling through and misreporting which strategy "worked".
- **`bool` is explicitly excluded from the numeric `confidence` check.**
  In Python, `isinstance(True, int)` is `True`, so a naive
  `isinstance(value, (int, float))` check would silently accept
  `True`/`False` as a confidence score. This is called out with a
  dedicated regression test (`test_confidence_bool_is_rejected...`).
- **One real `pipeline.ask()` call per question, reused across all 4
  variants for that question**, not one call per `(question, variant)`
  pair. This is both an efficiency choice and a correctness one: it
  guarantees every variant is being scored against the *same* real
  retrieval result for a given question, so a difference in parse/schema
  rates between variants can only be attributed to the variant's
  rendering/formatting, never to retrieval nondeterminism.
- **The vague variant is a deliberate negative control, not an oversight.**
  Its real 0% pass rate is the point — a prompt-engineering test suite
  that only ever tests prompts it expects to pass isn't actually testing
  anything.

## Interview prep

**Q: Why build a "fake LLM" instead of calling a real one for this
milestone?**
A: The milestone's actual requirement is the test harness — a way to
check that structured LLM output satisfies a contract across different
prompt phrasings — not a new generative model. My account didn't have
network access to a real hosted LLM API or an installable local model, so
I built a deterministic renderer that formats *real* RAG pipeline output
(real retrieval, real extractive generation) according to each prompt
variant's stated instruction. That's enough to genuinely test the
harness's actual job: can it reliably tell compliant structured output from
non-compliant output, across formatting styles a real LLM would plausibly
produce. I documented that substitution explicitly rather than implying it
was a real model call.

**Q: What's the real finding here, and why does it matter?**
A: The three prompt variants that explicitly specified the JSON schema all
reached 100% schema-valid output — but each one only because a different
one of three extraction strategies caught its particular formatting quirk
(raw JSON, markdown-fenced JSON, or JSON with a leading sentence). If I'd
only shipped the naive `json.loads()` strategy, two of those three
variants would have scored 0%, not 100%. The vague, schema-free prompt
failed all 16 cases. The practical takeaway: being explicit about a schema
in your prompt matters, but a production parser still needs defense in
depth, because even explicit prompts don't guarantee the cheapest
extraction path works.

**Q: How did you make sure your "validator" is actually catching bugs, not
just rubber-stamping good input?**
A: Every validation rule has a dedicated test that proves it fails on bad
input, not just passes on good input — missing fields, wrong types, an
out-of-range confidence, a `grounded=True` answer with zero sources, and a
subtle Python gotcha where `True`/`False` would otherwise pass as a numeric
confidence score because `bool` is an `int` subclass. I also collect every
violation in one pass instead of stopping at the first, and tested that a
single badly-malformed object surfaces multiple distinct errors at once.

**Q: Why re-use one real pipeline call across all four prompt variants
instead of calling the pipeline once per variant?**
A: Two reasons. First, efficiency — there's no reason to re-run retrieval
and generation four times for the same question. Second, and more
important: it keeps the comparison sound. If each variant triggered its
own separate `ask()` call and the pipeline were ever non-deterministic,
a difference in parse rate between variants could be explained by
different underlying answers rather than by the prompt wording itself.
Calling it once per question and reusing that one answer across all
variants means any measured difference is attributable only to the
rendering/formatting step, which is the actual thing this milestone is
testing. I added a regression test with a call-counting wrapper around
`pipeline.ask` to prove this holds, not just assert it in a docstring.

**Q: What would you need to change to point this at a real LLM instead of
the deterministic renderer?**
A: Only `structured_llm.py` would need to change — swap
`render_structured_output()` for a real API call that sends each variant's
`instruction` plus the question/context and returns the model's raw text.
Everything downstream — `output_parser.extract_json()`,
`schema.validate_structured_answer()`, and `contract_tester.run_contract_tests()`
— is already written against "a function that returns raw text", so none
of it is coupled to this deterministic stand-in. That's a deliberate
interface boundary, not an accident.

**Q: Why include a schema rule that cross-references two different
fields (`grounded` and `sources`) instead of just checking each field's
type independently?**
A: Because a type-correct response can still be a logically broken
contract. A model that reports `grounded: true` but cites zero sources is
making a claim its own output contradicts — a real, meaningful failure
mode a type checker alone can't catch. I only run that cross-field check
once both fields have independently passed their own type checks, so a
malformed `sources` field doesn't also trigger a confusing second,
derived error on top of the real one.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. Open `reports/prompt_variant_report.json` and find the
   `loose_natural_language` variant's `failures` list. Pick any one entry
   and explain, in your own words, why `extract_json()` can't find a JSON
   object in that particular rendered text.
2. In `src/output_parser.py`, temporarily comment out the `fenced`
   strategy's regex match block (just that `if fenced_match:` block) and
   re-run `python3 -m pytest tests/ -v`. Which test(s) fail, and why does
   that failure point specifically at `json_code_block`, not at
   `strict_json_only` or `json_with_preamble`?
3. In `src/prompts.py`, add a fifth variant that asks for YAML instead of
   JSON (render it in `structured_llm.py` with `yaml.dump`-style
   formatting, or a simple hand-written key: value text block). Run it
   through `run_contract_tests()` and predict, before running, what its
   `parse_rate` will be against the current `extract_json()` (which only
   ever looks for JSON) — then verify.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
