"""A real, persistent, Chroma-shaped vector store — Milestone 17.

**Toolchain substitution, documented honestly (same discipline as every prior
milestone — 3, 5, 8, 9, 10, 11, 13, 14, 16):** the roadmap specifies indexing
Milestone 16's chunks "in Chroma or FAISS". Checked both directly in this
environment:

    $ python3 -c "import chromadb"
    ModuleNotFoundError: No module named 'chromadb'
    $ python3 -c "import faiss"
    ModuleNotFoundError: No module named 'faiss'
    $ pip show chromadb faiss-cpu
    WARNING: Package(s) not found: chromadb, faiss-cpu

Neither is installed, and this account's Bash network access doesn't reach
PyPI to install either one (the same confirmed, unchanged constraint behind
every substitution in this repo since Milestone 3). Milestone 9 already built
a FAISS-``IndexFlatIP``-shaped brute-force index
(``projects/03-semantic-search-engine/src/vector_index.py``); this milestone
deliberately does **not** just reuse that file renamed, because the roadmap's
"Chroma or FAISS" choice matters architecturally and Chroma is the more
common real choice for RAG/chunk retrieval specifically (FAISS is a lower-
level ANN library; Chroma is a document-oriented vector *database* with
collections, metadata filtering, and on-disk persistence baked into its
public API) — so this module models **Chroma's actual public API shape**
instead: ``Client.get_or_create_collection(name)`` returns a ``Collection``
with ``add(ids, embeddings, documents, metadatas)`` and
``query(query_embeddings, n_results, where)``, returning the same
list-of-lists-per-query result shape the real ``chromadb`` client returns.

What's real here, not simulated:
- Actual persistence to a real on-disk SQLite database (not a JSON blob and
  not in-memory-only) — a collection written by one process and opened by a
  second, separate Python process reads back byte-identical vectors and
  metadata (`tests/test_chroma_store.py::test_persists_across_separate_process_instances`
  proves this with a real subprocess, not just two objects in one process).
- Real cosine-distance nearest-neighbor search via a single numpy matrix
  multiply, exactly the computation a flat/non-approximate Chroma or FAISS
  index performs under the hood for a corpus this small (a few thousand
  vectors or fewer) — Chroma's own default HNSW index is an *approximate*
  algorithm that exists purely to make this same search sub-linear at
  millions-of-vectors scale, which this project's ~25-chunk corpus never
  needs.
- A real ``where``-style metadata equality filter (Chroma supports much
  richer filter operators; this implements the common single/multi-key
  equality case, the one this project's own evaluation harness actually
  uses, documented as a deliberate subset rather than a full reimplementation
  of Chroma's filter DSL).

This module intentionally knows nothing about *how* embeddings were produced
(TF-IDF+SVD, a real transformer, anything else) — exactly the real Chroma
API's own separation of concerns, matching this repo's existing
``VectorIndex`` design in Milestone 9.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np


class CollectionEmptyError(RuntimeError):
    """Raised when .query() is called on a collection with no vectors."""


class DimensionMismatchError(ValueError):
    """Raised when an embedding's dimensionality doesn't match the collection's."""


class DuplicateIdError(ValueError):
    """Raised when .add() is called with an id already present in the collection."""


@dataclass(frozen=True)
class QueryResult:
    """One row of a query result — mirrors one "slot" of chromadb's
    per-query ``ids``/``distances``/``documents``/``metadatas`` lists,
    flattened into a single object for a nicer Python API than chromadb's
    own parallel-list-of-lists return shape (documented below)."""

    id: str
    distance: float
    document: str | None
    metadata: dict


class Collection:
    """A single named collection of (id, embedding, document, metadata)
    records, backed by a real SQLite table — the same role chromadb's
    ``Collection`` object plays, with the same four-field record shape.

    Distance metric: cosine distance (``1 - cosine_similarity``), chosen
    explicitly (mirroring chromadb's own ``collection_metadata={"hnsw:space":
    "cosine"}`` option) because the embeddings this project indexes
    (Milestone 8's L2-normalized TF-IDF+SVD vectors) are designed to be
    compared by cosine similarity, not raw Euclidean distance.
    """

    def __init__(self, conn: sqlite3.Connection, name: str, dim: int, lock: threading.Lock) -> None:
        self._conn = conn
        self.name = name
        self.dim = dim
        # Milestone 34 ("agent error recovery") added a real, wall-clock
        # tool-call timeout that runs each tool call in a worker thread
        # (`projects/23-agent-error-recovery/src/timeout_wrapper.py`). That
        # surfaced a real bug here: this collection's `sqlite3.Connection`
        # was created in whichever thread first opened `ChromaLikeClient`
        # (normally the main thread), and Python's `sqlite3` module refuses
        # by default to let any *other* thread use a connection it didn't
        # create ("SQLite objects created in a thread can only be used in
        # that same thread"). `ChromaLikeClient` now opens its connection
        # with `check_same_thread=False` (see below) to allow that, and
        # `self._lock` (the one `threading.Lock` shared by every `Collection`
        # pulled off the same `ChromaLikeClient`) serializes every actual
        # use of the connection, since `sqlite3.Connection` objects are not
        # safe for *concurrent* use from multiple threads even with that
        # flag set. This portfolio never issues two tool calls against the
        # same store concurrently (every agent built so far calls tools
        # synchronously, one at a time -- see Milestone 20-22's `Tool`
        # protocol), so the lock here is a correctness belt-and-suspenders
        # measure for any future concurrent caller, not a fix for an
        # observed race.
        self._lock = lock

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM chunks WHERE collection = ?", (self.name,)
            ).fetchone()
        return int(row[0])

    def add(
        self,
        ids: list[str],
        embeddings: np.ndarray,
        documents: list[str] | None = None,
        metadatas: list[dict] | None = None,
    ) -> None:
        """Add a batch of records. Rejects duplicate ids (against both this
        call's own ids and ids already persisted) and dimension mismatches
        up front, rather than silently overwriting or corrupting the index —
        the same fail-fast discipline Milestone 9's ``VectorIndex.add``
        uses."""
        embeddings = np.asarray(embeddings, dtype=np.float64)
        if embeddings.ndim != 2:
            raise ValueError(f"embeddings must be 2-D (n, dim); got shape {embeddings.shape}")
        if embeddings.shape[1] != self.dim:
            raise DimensionMismatchError(
                f"collection {self.name!r} expects dim={self.dim}, got {embeddings.shape[1]}"
            )
        if len(ids) != embeddings.shape[0]:
            raise ValueError(
                f"ids length ({len(ids)}) must match number of embeddings ({embeddings.shape[0]})"
            )
        if len(set(ids)) != len(ids):
            raise DuplicateIdError("duplicate id(s) within this single add() call")
        if documents is None:
            documents = [None] * len(ids)
        elif len(documents) != len(ids):
            raise ValueError("documents length must match ids length")
        if metadatas is None:
            metadatas = [{} for _ in ids]
        elif len(metadatas) != len(ids):
            raise ValueError("metadatas length must match ids length")

        with self._lock:
            existing = {
                row[0]
                for row in self._conn.execute(
                    "SELECT id FROM chunks WHERE collection = ?", (self.name,)
                ).fetchall()
            }
            clashing = existing & set(ids)
            if clashing:
                raise DuplicateIdError(
                    f"id(s) already in collection {self.name!r}: {sorted(clashing)}"
                )

            rows = [
                (
                    ids[i],
                    self.name,
                    embeddings[i].astype(np.float64).tobytes(),
                    documents[i],
                    json.dumps(metadatas[i]),
                )
                for i in range(len(ids))
            ]
            self._conn.executemany(
                "INSERT INTO chunks (id, collection, embedding, document, metadata) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            self._conn.commit()

    def get(self, ids: list[str] | None = None) -> list[QueryResult]:
        """Fetch records by id (or every record in the collection if
        ``ids`` is omitted), with no similarity ranking — mirrors
        chromadb's ``Collection.get()``."""
        with self._lock:
            if ids is None:
                cursor = self._conn.execute(
                    "SELECT id, document, metadata FROM chunks WHERE collection = ?",
                    (self.name,),
                )
            else:
                placeholders = ",".join("?" for _ in ids)
                cursor = self._conn.execute(
                    f"SELECT id, document, metadata FROM chunks "  # noqa: S608
                    f"WHERE collection = ? AND id IN ({placeholders})",
                    (self.name, *ids),
                )
                # S608 false positive: the f-string only interpolates a fixed
                # count of literal "?" placeholders (one per id); every actual
                # value, including every id, is still passed as a real bound
                # parameter via `execute`'s second argument, so there's no SQL
                # injection surface here -- the same category of false positive
                # Milestone 13's README documents for `hashlib.md5`-as-ETag.
            fetched = cursor.fetchall()
        return [
            QueryResult(id=row[0], distance=0.0, document=row[1], metadata=json.loads(row[2]))
            for row in fetched
        ]

    def query(
        self,
        query_embeddings: np.ndarray,
        n_results: int = 5,
        where: dict | None = None,
    ) -> list[list[QueryResult]]:
        """Nearest-neighbor search by cosine distance.

        Accepts a batch of query vectors (shape ``(n_queries, dim)``) and
        returns one ranked result list per query, closest first — the same
        batched shape as chromadb's own ``query(query_embeddings=[...])``
        (which returns ``{"ids": [[...], [...]], ...}``, one inner list per
        query). ``where`` is an optional metadata equality filter, e.g.
        ``{"doc_id": "doc-004"}`` or ``{"strategy": "sentence_aware"}``,
        applied *before* ranking (matching real Chroma's pre-filter
        semantics) rather than after top-k truncation, so a filtered query
        can still return up to ``n_results`` matches instead of fewer.
        """
        query_embeddings = np.asarray(query_embeddings, dtype=np.float64)
        if query_embeddings.ndim == 1:
            query_embeddings = query_embeddings.reshape(1, -1)
        if query_embeddings.shape[1] != self.dim:
            raise DimensionMismatchError(
                f"collection {self.name!r} expects dim={self.dim}, "
                f"got query dim={query_embeddings.shape[1]}"
            )

        with self._lock:
            rows = self._conn.execute(
                "SELECT id, embedding, document, metadata FROM chunks WHERE collection = ?",
                (self.name,),
            ).fetchall()
        if not rows:
            raise CollectionEmptyError(
                f"collection {self.name!r} is empty; call .add() before .query()"
            )

        ids = [r[0] for r in rows]
        vectors = np.stack([np.frombuffer(r[1], dtype=np.float64) for r in rows])
        documents = [r[2] for r in rows]
        metadatas = [json.loads(r[3]) for r in rows]

        keep_mask = np.ones(len(rows), dtype=bool)
        if where:
            for i, meta in enumerate(metadatas):
                if not all(meta.get(k) == v for k, v in where.items()):
                    keep_mask[i] = False

        kept_indices = np.where(keep_mask)[0]
        results: list[list[QueryResult]] = []
        for q in query_embeddings:
            if len(kept_indices) == 0:
                results.append([])
                continue
            q_norm = np.linalg.norm(q)
            v_subset = vectors[kept_indices]
            v_norms = np.linalg.norm(v_subset, axis=1)
            denom = v_norms * q_norm
            denom[denom == 0] = 1e-12
            cosine_sim = (v_subset @ q) / denom
            distance = 1.0 - cosine_sim
            order = np.argsort(distance)[: min(n_results, len(kept_indices))]
            results.append(
                [
                    QueryResult(
                        id=ids[kept_indices[i]],
                        distance=float(distance[i]),
                        document=documents[kept_indices[i]],
                        metadata=metadatas[kept_indices[i]],
                    )
                    for i in order
                ]
            )
        return results


class ChromaLikeClient:
    """A small, real, persistent "Chroma-like" client: opens (and creates,
    if missing) a single SQLite database file holding every collection, the
    same single-file-persistence-directory model as chromadb's own
    ``PersistentClient(path=...)``.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # `check_same_thread=False`: see the long comment in `Collection.__init__`
        # above (added for Milestone 34) -- a tool wrapped in a wall-clock
        # timeout runs on a worker thread, not whichever thread opened this
        # client, so the default same-thread-only restriction must be
        # relaxed. `self._lock` (shared with every `Collection` this client
        # hands out) is what keeps that safe.
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._lock = threading.Lock()
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT NOT NULL,
                collection TEXT NOT NULL,
                embedding BLOB NOT NULL,
                document TEXT,
                metadata TEXT NOT NULL,
                PRIMARY KEY (collection, id)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS collection_meta (
                name TEXT PRIMARY KEY,
                dim INTEGER NOT NULL
            )
            """
        )
        self._conn.commit()

    def get_or_create_collection(self, name: str, dim: int | None = None) -> Collection:
        with self._lock:
            row = self._conn.execute(
                "SELECT dim FROM collection_meta WHERE name = ?", (name,)
            ).fetchone()
            if row is not None:
                existing_dim = int(row[0])
                if dim is not None and dim != existing_dim:
                    raise DimensionMismatchError(
                        f"collection {name!r} already exists with dim={existing_dim}, "
                        f"requested dim={dim}"
                    )
                return Collection(self._conn, name, existing_dim, self._lock)
            if dim is None:
                raise ValueError(
                    f"collection {name!r} does not exist yet; dim is required to create it"
                )
            self._conn.execute(
                "INSERT INTO collection_meta (name, dim) VALUES (?, ?)", (name, dim)
            )
            self._conn.commit()
            return Collection(self._conn, name, dim, self._lock)

    def delete_collection(self, name: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM chunks WHERE collection = ?", (name,))
            self._conn.execute("DELETE FROM collection_meta WHERE name = ?", (name,))
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> ChromaLikeClient:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
