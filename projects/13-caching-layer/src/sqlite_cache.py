"""Milestone 24: a real, generic, disk-backed cache (SQLite, stdlib only).

The roadmap asks for "a caching layer for repeated queries/embeddings
(free, local -- e.g. SQLite or disk cache) with tests proving cache hits
avoid redundant LLM calls." This module is the one, generic cache
primitive every other module in this project builds on: a key/value store
backed by a real SQLite file (or an in-memory database for tests), with
no third-party dependency at all -- `sqlite3` and `json` are both in the
Python standard library, so this needs no network access and nothing to
substitute, unlike almost every prior milestone in this repo.

Design notes, stated honestly:

- **Why SQLite over a plain dict or `functools.lru_cache`:** an in-process
  dict (or `lru_cache`) only caches for the lifetime of one Python process.
  The actual milestone requirement is a cache that survives *between* runs
  of the demo script / API process -- "repeated queries" plausibly means
  across restarts, e.g. a RAG API that gets redeployed but shouldn't have
  to recompute embeddings for the same chunks every time it boots. SQLite
  gives real cross-process, cross-restart persistence to a single file on
  disk, proven below the same way Milestone 17's `ChromaLikeClient` proves
  its own persistence: by closing the connection, reopening a fresh one
  against the same file, and reading the value back.
- **Why a generic `SqliteCache`, not two separate embedding/answer
  caches:** both "repeated embeddings" and "repeated queries" are the same
  underlying problem -- hash a deterministic input to a stable key, store
  a JSON-serializable value, skip recomputation on a hit. Building one
  well-tested primitive and layering two *thin, purpose-specific* wrappers
  on top (`CachingEmbedder`, `CachingRagPipeline` -- see those modules) is
  less code and less duplicated-test-surface than two near-identical
  caches, and matches this repo's existing "import, don't copy" discipline
  (e.g. Milestone 23 reusing Milestone 18's scoring primitives directly).
- **Value encoding:** values are stored as a JSON string (`json.dumps`),
  not a Python pickle. Pickle can execute arbitrary code on load, which is
  a real risk for a cache file that might be copied around or shared
  between environments; JSON is inert data. This does mean a cached value
  must be JSON-serializable (numbers, strings, lists, dicts, bools, None)
  -- true for every value this project ever caches (embedding vectors are
  stored as plain `list[float]`, not `numpy.ndarray`).
- **Hit/miss accounting lives here, once:** `stats()` returns real counters
  (`hits`, `misses`, `hit_rate`) so every wrapper and the demo script can
  report real cache-effectiveness numbers instead of eyeballing timings.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CacheStats:
    """A snapshot of this cache instance's hit/miss counters since it was
    constructed (not a lifetime-of-the-file total -- a fresh `SqliteCache`
    object opened against an existing file starts its own counters at
    zero, even though the rows already on disk are real, inherited hits
    waiting to happen)."""

    hits: int
    misses: int

    @property
    def total(self) -> int:
        return self.hits + self.misses

    @property
    def hit_rate(self) -> float:
        return self.hits / self.total if self.total else 0.0

    def to_dict(self) -> dict:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "total": self.total,
            "hit_rate": round(self.hit_rate, 4),
        }


class SqliteCache:
    """A generic, persistent key -> JSON-value cache backed by SQLite.

    `db_path=":memory:"` (the default) gives a fast, throwaway database --
    the right choice for most unit tests. Passing a real file path
    persists entries to disk across process restarts, the same
    `":memory:"`-by-default / real-path-when-asked convention Milestone
    17's `ChromaLikeClient` and Milestone 19's `RagPipeline.build_default`
    already use in this repo.
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cache_entries (
                cache_key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                created_at_unix REAL NOT NULL
            )
            """
        )
        self._conn.commit()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> tuple[bool, Any]:
        """Returns `(found, value)`. `found=False` means a real cache miss
        (and counts as one); the caller is responsible for computing the
        real value and calling `.set(key, value)` itself -- kept explicit
        (rather than a single `get_or_compute`) so every call site in this
        project can be independently unit-tested for "did the underlying,
        expensive function actually get skipped on a hit," the specific
        thing this milestone has to prove."""
        row = self._conn.execute(
            "SELECT value_json FROM cache_entries WHERE cache_key = ?", (key,)
        ).fetchone()
        if row is None:
            self._misses += 1
            return False, None
        self._hits += 1
        return True, json.loads(row[0])

    def set(self, key: str, value: Any) -> None:
        import time

        self._conn.execute(
            """
            INSERT INTO cache_entries (cache_key, value_json, created_at_unix)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                value_json = excluded.value_json,
                created_at_unix = excluded.created_at_unix
            """,
            (key, json.dumps(value), time.time()),
        )
        self._conn.commit()

    def get_or_compute(self, key: str, compute_fn: Callable[[], Any]) -> tuple[Any, bool]:
        """Convenience wrapper over `get`/`set` for call sites that don't
        need their own hit/miss assertions. Returns `(value, was_cache_hit)`.
        `compute_fn` is only ever invoked on a real miss -- the one
        behavior this whole milestone exists to prove, exercised directly
        in `tests/test_sqlite_cache.py::test_get_or_compute_skips_compute_fn_on_hit`.
        """
        found, value = self.get(key)
        if found:
            return value, True
        value = compute_fn()
        self.set(key, value)
        return value, False

    def contains(self, key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM cache_entries WHERE cache_key = ?", (key,)
        ).fetchone()
        return row is not None

    def count(self) -> int:
        """Real number of rows currently on disk/in-memory -- used to prove
        persistence (count survives a close + reopen against the same
        file) and to prove a second identical demo run adds zero new
        rows."""
        row = self._conn.execute("SELECT COUNT(*) FROM cache_entries").fetchone()
        return int(row[0])

    def stats(self) -> CacheStats:
        return CacheStats(hits=self._hits, misses=self._misses)

    def clear(self) -> None:
        self._conn.execute("DELETE FROM cache_entries")
        self._conn.commit()
        self._hits = 0
        self._misses = 0

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SqliteCache:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


__all__ = ["CacheStats", "SqliteCache"]
