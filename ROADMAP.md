# 60-Day AI/ML Engineering Roadmap

Status: restarting from Day 1 on 2026-12-04 — no prior roadmap was recoverable (repo was
empty, and no durable project files survived from earlier sessions). This roadmap is a
living document: the daily task should refine it as it learns what's realistic, but should
not silently abandon milestones — any change gets a note in PROGRESS.md explaining why.

Constraints for every project on this roadmap:
- Free tools and services only (open-source models/libraries, free-tier APIs, local
  compute). No paid cloud resources, no paid API keys, unless the human owner explicitly
  unblocks one in chat first.
- Every milestone must end in something runnable and tested, with real `pytest` (or
  equivalent) output recorded in PROGRESS.md — not a description of expected behavior.

## Phase 1 (Days 1–15): Foundations
- [x] Project environment setup, repo conventions, testing discipline. (Day 1)
- [x] Classical ML end-to-end project (data -> features -> model -> evaluation -> tests).
      See `projects/01-classical-ml-pipeline/` — breast cancer classification,
      16/16 tests passing, logistic regression + random forest compared. (Day 1)
- [ ] Intro to transformers / embeddings using free, local, or free-tier models.

## Phase 2 (Days 16–30): Applied NLP & RAG
- Build a retrieval-augmented generation pipeline using free vector stores
  (e.g. Chroma, FAISS) and a free-tier or local LLM.
- Evaluation harness for RAG quality (retrieval precision/recall, answer grounding).

## Phase 3 (Days 31–45): Agents & Tooling
- Tool-using agent project (task planning, function calling, error recovery).
- Add real automated tests and CI-style checks (even if CI itself isn't connected yet).

## Phase 4 (Days 46–60): Capstone & Portfolio Polish
- One larger capstone project combining the above (e.g. an agentic RAG assistant over a
  real, free dataset).
- Documentation pass: READMEs, architecture notes, and a final portfolio summary.

Each phase/day will be broken into concrete next-tasks inside PROGRESS.md as work
actually happens — this file tracks the shape of the program, PROGRESS.md tracks the
truth of what got done.
