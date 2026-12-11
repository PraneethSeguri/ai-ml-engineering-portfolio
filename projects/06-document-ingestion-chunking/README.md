# Project 06 — Document Ingestion & Chunking Pipeline

**Milestone 16** on the program's `ROADMAP.md`: "Document ingestion & chunking
pipeline (free local text data) with tests for chunk boundaries and metadata
preservation." This is the first Phase 2 project (Applied NLP, RAG & Vector
Databases) and the foundation everything else in Phase 2 builds on: Milestone
17 (vector database) indexes this project's chunks, and Milestone 19 (full RAG
pipeline) retrieves from that index to answer questions.

---

## What this is, in plain language

Before a document can be searched or handed to a language model, it has to be
broken into smaller pieces ("chunks") and each piece has to remember exactly
where it came from. This project is that step, built and tested on its own,
*before* any embedding model or vector database gets involved — the same
"small, independently-testable stages" discipline Project 01 used for
data → features → train → evaluate.

Two real constraints force chunking to exist at all:

1. **Context limits.** Embedding models and language models both have a
   maximum input length. A multi-paragraph document simply cannot be embedded
   or fed to a model in one piece.
2. **Retrieval precision.** Even if a long document *could* fit, one embedding
   representing five different topics is a worse search target than five
   separate embeddings, each representing one topic cleanly.

This project implements two different chunking strategies over a small, free,
local corpus of five original short documents (`data/corpus.py` — no download,
no API key, no scraping), and tests both for the two things that actually
matter in a RAG system:

- **Boundary correctness** — does every chunk respect its configured size
  limit, do consecutive chunks overlap by exactly the configured amount, and
  — critically — does the sentence-aware strategy ever cut a sentence in
  half? (It must not, by construction.)
- **Metadata preservation** — can every chunk be traced back to exactly which
  document, which title, which character offsets in the original text it came
  from? This is what lets a later RAG answer show a real citation instead of
  an untraceable blob of text.

## The two chunking strategies

**`chunk_fixed_size`** — splits the document into fixed-size character
windows with configurable overlap (default: 400 chars, 80 overlap). Simple
and predictable, but can and does cut a sentence in half at a boundary.

**`chunk_by_sentences`** — first splits the document into sentences (see
"toolchain substitution" below), then greedily packs whole sentences into a
chunk until adding the next sentence would exceed `max_chars`, at which point
it starts a new chunk. A configurable number of trailing sentences from one
chunk are repeated at the start of the next chunk (sentence-granularity
overlap, the same idea as the fixed-size strategy's character overlap). A
single sentence longer than `max_chars` on its own is kept whole in its own
oversized chunk rather than ever being truncated or split mid-word — losing
text silently would defeat the entire point of this milestone.

## Toolchain substitution — documented honestly, same discipline as every prior milestone

Real sentence segmentation is usually done with a proper NLP library (spaCy,
NLTK's `punkt`, or a transformer-based sentence splitter). Checked first:

```
$ python3 -c "import nltk"
ModuleNotFoundError: No module named 'nltk'
$ python3 -c "import spacy"
ModuleNotFoundError: No module named 'spacy'
```

Neither is installed, and this account's Bash network access is off for
package installs (`pip install` is refused before it reaches PyPI) — the same
root cause documented in every prior milestone's toolchain checks (3, 5, 8, 9,
10, 11). Built a real regex-based sentence splitter instead
(`split_into_sentences` in `src/chunker.py`): split on `.`/`!`/`?` followed by
whitespace and a capital letter or digit, with a negative lookbehind so a
decimal number like `3.01` is not mistaken for a sentence boundary. This is
**not** a production-grade sentence tokenizer — it has no abbreviation list
(it would mis-split "Dr. Smith arrived." in two) — and the README says so
plainly rather than overselling it. It is explicitly tested
(`test_split_into_sentences_does_not_split_on_decimal_numbers`) against the
one false-split case that actually occurs in this project's real corpus
(test timing figures like "3.01s" elsewhere in this repo), and the chunker's
own tests prove the one guarantee that actually matters for RAG correctness
regardless of tokenizer quality: **no sentence, correctly split or not, is
ever cut in half across a chunk boundary.**

## Architecture

```mermaid
flowchart TD
    A["data/corpus.py<br/>5 free local text docs"] --> B["src/loader.py<br/>load_from_records /<br/>load_from_directory"]
    B --> C["Document<br/>doc_id, title, source,<br/>normalized text, metadata"]
    C --> D1["chunk_fixed_size()<br/>char windows + overlap"]
    C --> D2["chunk_by_sentences()<br/>whole sentences, never split"]
    D1 --> E["Chunk<br/>chunk_id, doc_id, title,<br/>source, start/end char,<br/>strategy, metadata"]
    D2 --> E
    E --> F["scripts/run_ingestion.py<br/>reports/chunking_report.json"]
    E -.future.-> G["Milestone 17:<br/>vector index<br/>(embed + store chunks)"]

    style G stroke-dasharray: 5 5
```

## Implementation guide

**Run the demo/report script** (from this project's directory):
```
python3 scripts/run_ingestion.py
```
This loads all 5 built-in documents, chunks each one with both strategies,
prints a per-document and overall summary, and writes
`reports/chunking_report.json`.

**Run the tests:**
```
python3 -m pytest tests/ -v
```

**Key design decisions and trade-offs:**

- **Chunks carry full provenance, not just text.** Every `Chunk` has
  `doc_id`, `title`, `source`, `chunk_index`, `start_char`/`end_char` into the
  *original* document text, and a `strategy` tag. This is more upfront work
  than returning a bare list of strings, but Milestone 17's vector index and
  any later citation-surfacing feature (Milestone 23) need this metadata to
  exist from day one — retrofitting provenance onto an already-built index
  later would be much more painful than building it in now.
- **Text normalization happens once, in the loader, not in the chunker.**
  `src/loader.py` normalizes unicode (NFC) and line endings (CRLF/CR → LF)
  *before* chunking, so chunk character offsets are computed against one
  stable representation of the text. Normalizing inside the chunker itself
  would make offsets depend on which normalization pass ran first — a subtle
  bug class worth designing away rather than testing around.
- **Oversized sentences are kept whole, not truncated.** `chunk_by_sentences`
  could have silently truncated an unusually long sentence to fit
  `max_chars`. That would lose real text with no way to know it happened.
  Instead it's kept intact in its own (oversized) chunk, flagged in that
  chunk's `metadata["oversized_single_sentence"]`, so a future caller can
  choose to re-split, log, or alert on it rather than data loss happening
  invisibly.
- **Sentence-aware overlap is sentence-granularity, not character-granularity.**
  Repeating a *whole* trailing sentence (rather than the last N characters,
  which could itself land mid-sentence) keeps every chunk's content
  internally coherent — the overlap doesn't introduce its own half-sentence
  fragments.
- **No embedding or vector-store code lives here.** Scope discipline: this
  milestone is ingestion + chunking only, mirroring how Project 01 kept
  `data.py`/`features.py`/`train.py`/`evaluate.py` as separate, independently
  tested stages rather than one script that does everything. Milestone 17
  will import `Document`/`Chunk` from this project the same way Project 03
  imported Project 02's `SentenceEmbedder` (a `sys.path` addition to the
  sibling project, not a copy-paste).

## Real test results

```
$ python3 -m pytest tests/ -v
...
tests/test_chunker.py::test_fixed_size_rejects_invalid_config PASSED
tests/test_chunker.py::test_fixed_size_single_chunk_when_text_fits PASSED
tests/test_chunker.py::test_fixed_size_no_chunk_exceeds_configured_size PASSED
tests/test_chunker.py::test_fixed_size_offsets_reconstruct_exact_substrings PASSED
tests/test_chunker.py::test_fixed_size_covers_entire_text_with_overlap PASSED
tests/test_chunker.py::test_fixed_size_consecutive_chunks_actually_overlap PASSED
tests/test_chunker.py::test_fixed_size_chunk_index_is_monotonic_from_zero PASSED
tests/test_chunker.py::test_fixed_size_terminates_for_tiny_step PASSED
tests/test_chunker.py::test_fixed_size_metadata_preserves_source_doc_fields PASSED
tests/test_chunker.py::test_fixed_size_chunk_ids_are_unique_and_traceable PASSED
tests/test_chunker.py::test_split_into_sentences_basic PASSED
tests/test_chunker.py::test_split_into_sentences_empty_text PASSED
tests/test_chunker.py::test_split_into_sentences_does_not_split_on_decimal_numbers PASSED
tests/test_chunker.py::test_sentence_chunk_rejects_invalid_config PASSED
tests/test_chunker.py::test_sentence_chunk_never_splits_a_sentence PASSED
tests/test_chunker.py::test_sentence_chunk_respects_max_chars_when_sentences_fit PASSED
tests/test_chunker.py::test_sentence_chunk_keeps_oversized_single_sentence_whole PASSED
tests/test_chunker.py::test_sentence_chunk_offsets_match_original_text PASSED
tests/test_chunker.py::test_sentence_chunk_overlap_repeats_trailing_sentences PASSED
tests/test_chunker.py::test_sentence_chunk_no_overlap_means_no_repeated_sentences PASSED
tests/test_chunker.py::test_sentence_chunk_metadata_preserves_source_doc_fields PASSED
tests/test_chunker.py::test_both_strategies_cover_full_builtin_corpus_without_losing_docs PASSED
tests/test_chunker.py::test_chunk_index_resets_per_document PASSED
tests/test_loader.py::test_document_rejects_empty_doc_id PASSED
tests/test_loader.py::test_document_rejects_empty_text PASSED
tests/test_loader.py::test_load_from_records_basic_shape PASSED
tests/test_loader.py::test_load_from_records_rejects_missing_field PASSED
tests/test_loader.py::test_load_from_records_rejects_duplicate_doc_id PASSED
tests/test_loader.py::test_load_from_records_rejects_all_whitespace_text PASSED
tests/test_loader.py::test_normalization_strips_trailing_whitespace_and_crlf PASSED
tests/test_loader.py::test_metadata_preserves_char_counts PASSED
tests/test_loader.py::test_load_from_directory_reads_txt_files_sorted PASSED
tests/test_loader.py::test_load_from_directory_missing_dir_raises PASSED
tests/test_loader.py::test_load_builtin_corpus_returns_nonempty_unique_docs PASSED
tests/test_loader.py::test_load_builtin_corpus_is_deterministic PASSED

35 passed in 0.07s
```

## Real demonstration run

```
$ python3 scripts/run_ingestion.py
Loaded 5 documents from the built-in corpus.

[doc-001] 'What is Overfitting' (1028 chars)
  fixed_size:     3 chunks
  sentence_aware: 5 chunks
[doc-002] 'Train/Validation/Test Splits' (887 chars)
  fixed_size:     3 chunks
  sentence_aware: 5 chunks
[doc-003] 'Embeddings in Plain Language' (999 chars)
  fixed_size:     3 chunks
  sentence_aware: 3 chunks
[doc-004] 'Retrieval-Augmented Generation (RAG)' (1489 chars)
  fixed_size:     5 chunks
  sentence_aware: 6 chunks
[doc-005] 'Why Chunk Documents at All' (1162 chars)
  fixed_size:     4 chunks
  sentence_aware: 6 chunks

Overall: {'num_documents': 5,
  'fixed_size': {'num_chunks': 18, 'avg_chunk_chars': 366.9, 'min_chunk_chars': 202, 'max_chunk_chars': 400},
  'sentence_aware': {'num_chunks': 25, 'avg_chunk_chars': 284.5, 'min_chunk_chars': 103, 'max_chunk_chars': 430}}

Wrote report to reports/chunking_report.json
```

Worth noting honestly: `sentence_aware`'s `max_chunk_chars` (430) is slightly
*above* its configured `max_chars=400`. That's not a bug — it's the
documented, tested, and intentional "oversized single sentence" behavior
(`test_sentence_chunk_keeps_oversized_single_sentence_whole`): one sentence
in the real corpus is 430 characters long on its own, and the strategy keeps
it whole rather than truncating it. `sentence_aware` also produces more total
chunks (25 vs. 18) at the same nominal size than `fixed_size`, because it
can't pack a sentence partially — if the next whole sentence would overflow
the limit, that chunk ends early, leaving some headroom unused.

## Interview prep

**Q: Why not just embed each entire document instead of chunking first?**
A: Two separate reasons force chunking, and I'd want to name both. First,
embedding models and LLMs have a maximum context length, so a long document
literally doesn't fit as one input. Second, even when it would fit, one
embedding vector trying to represent a five-topic document is a worse
retrieval target than five vectors each representing one focused idea — a
query about topic three would get diluted by noise from topics one, two,
four, and five all mixed into the same vector.

**Q: What's the trade-off between your fixed-size and sentence-aware chunking
strategies?**
A: Fixed-size is simpler and gives you a hard, predictable upper bound on
chunk size, which matters if you're close to a model's context limit. But it
can slice a sentence in half at a chunk boundary, which can hand a retriever
or an LLM half a thought with no context. Sentence-aware chunking never does
that — I made it a hard invariant, tested directly — but it gives up the hard
size bound: a single real sentence in my corpus is 430 characters, 30 over my
400-char target, and I chose to keep it whole rather than truncate or split
it, because silently losing text seemed like the worse failure mode for a
system whose whole job is answering questions grounded in that text.

**Q: How did you test "metadata preservation" specifically, and why does that
matter for RAG?**
A: Every chunk carries its source doc_id, title, source, chunk_index, and
exact start/end character offsets into the original document. I tested that
those fields are identical across every chunk produced from one document,
that chunk_ids are globally unique, and that slicing the original document's
text at `[start_char:end_char]` reproduces the chunk's text exactly. That
last check matters most: if the offsets ever drifted from the real text —
say, because I normalized whitespace after computing offsets instead of
before — a RAG system's "here's the source" citation would point at the wrong
text, which is a much worse failure than no citation at all, because it looks
trustworthy while being wrong.

**Q: You didn't have access to spaCy or NLTK for sentence splitting — how did
you handle that honestly instead of just claiming it worked?**
A: I checked both were actually unavailable (not installed, and `pip install`
genuinely refused by this environment's network policy, not just assumed), 
then built a regex-based splitter with one specific, tested fix for the one
false-split case I actually hit in my real corpus — decimal numbers like
"3.01s". I was explicit in the README that this isn't a production sentence
tokenizer; it has no abbreviation list, so something like "Dr. Smith" would
split wrong. What I did guarantee and test directly is the property that
actually matters for correctness here: no matter how sentence splitting goes,
no sentence — correctly identified or not — is ever cut across two chunks.

**Q: How would this change if you had ten thousand documents instead of
five?**
A: The algorithms don't change, but two things would: I'd want streaming
ingestion rather than loading every document into memory at once (the loader
already processes files one at a time from a directory, so that's a smaller
change than it sounds), and I'd want to measure chunking *throughput*, not
just correctness, since a regex-based sentence splitter is going to be slower
per character than a compiled tokenizer. I'd also want real diversity
metrics — average/median chunk size, size distribution, how many oversized
sentences got flagged — rather than eyeballing five documents' worth of
output, which is part of why `run_ingestion.py` already writes a structured
JSON report instead of just printing to the console.

**Q: What would you build next on top of this?**
A: Exactly what Milestone 17 on this program's roadmap is: take these
`Chunk` objects, embed each one's text (reusing Project 02's embedder the
same way Project 03 did), and store the embeddings in a vector index so a
query can retrieve the most relevant chunks — this project's `chunk_id`,
`doc_id`, and character offsets are the metadata that index will need to
carry alongside each vector so a retrieved chunk can be traced back and
cited.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. Run `python3 scripts/run_ingestion.py` yourself and open
   `reports/chunking_report.json`. For `doc-004` (the RAG document, the
   longest one in the corpus), compare `fixed_size_chunks` vs.
   `sentence_aware_chunks`. Which strategy produced more chunks for that
   document, and does that match what the README says about why
   sentence-aware chunking tends to produce more chunks at the same nominal
   size?
2. Open `src/chunker.py` and find `test_sentence_chunk_keeps_oversized_single_sentence_whole`
   in `tests/test_chunker.py`. Try changing that test's `max_chars=50` to
   `max_chars=5000` and rerun `python3 -m pytest tests/test_chunker.py -v`.
   Does the test still pass? Why or why not — what does `oversized_single_sentence`
   actually depend on?
3. Pick any two consecutive chunks from a `chunk_fixed_size` call with
   `overlap=80` (you can print them from a short Python snippet using
   `load_builtin_corpus()` and `chunk_fixed_size()`). Find the actual
   repeated substring between them and confirm it's exactly 80 characters
   long, character-for-character.

Report back in chat what you found for #1 and #3 — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
