import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from chroma_store import (  # noqa: E402
    ChromaLikeClient,
    CollectionEmptyError,
    DimensionMismatchError,
    DuplicateIdError,
)


def _unit_vectors(vectors: list[list[float]]) -> np.ndarray:
    arr = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / norms


@pytest.fixture
def client(tmp_path):
    c = ChromaLikeClient(tmp_path / "store.sqlite3")
    yield c
    c.close()


# --------------------------------------------------------------------------
# collection creation
# --------------------------------------------------------------------------


def test_get_or_create_collection_creates_with_given_dim(client):
    col = client.get_or_create_collection("c1", dim=3)
    assert col.dim == 3
    assert col.count() == 0


def test_get_or_create_collection_returns_same_collection_on_second_call(client):
    col1 = client.get_or_create_collection("c1", dim=3)
    col1.add(["a"], _unit_vectors([[1, 0, 0]]))
    col2 = client.get_or_create_collection("c1")  # no dim needed, already exists
    assert col2.count() == 1


def test_get_or_create_collection_without_dim_for_new_name_raises(client):
    with pytest.raises(ValueError):
        client.get_or_create_collection("brand_new")


def test_get_or_create_collection_dim_mismatch_on_existing_raises(client):
    client.get_or_create_collection("c1", dim=3)
    with pytest.raises(DimensionMismatchError):
        client.get_or_create_collection("c1", dim=4)


# --------------------------------------------------------------------------
# add()
# --------------------------------------------------------------------------


def test_add_and_count(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b"], _unit_vectors([[1, 0], [0, 1]]))
    assert col.count() == 2


def test_add_stores_documents_and_metadata(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(
        ["a"],
        _unit_vectors([[1, 0]]),
        documents=["hello world"],
        metadatas=[{"doc_id": "doc-1"}],
    )
    [record] = col.get(["a"])
    assert record.document == "hello world"
    assert record.metadata == {"doc_id": "doc-1"}


def test_add_rejects_duplicate_id_within_same_call(client):
    col = client.get_or_create_collection("c1", dim=2)
    with pytest.raises(DuplicateIdError):
        col.add(["a", "a"], _unit_vectors([[1, 0], [0, 1]]))


def test_add_rejects_id_already_in_collection(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a"], _unit_vectors([[1, 0]]))
    with pytest.raises(DuplicateIdError):
        col.add(["a"], _unit_vectors([[0, 1]]))


def test_add_rejects_dimension_mismatch(client):
    col = client.get_or_create_collection("c1", dim=2)
    with pytest.raises(DimensionMismatchError):
        col.add(["a"], np.array([[1.0, 0.0, 0.0]]))


def test_add_rejects_mismatched_ids_and_embeddings_length(client):
    col = client.get_or_create_collection("c1", dim=2)
    with pytest.raises(ValueError):
        col.add(["a", "b"], _unit_vectors([[1, 0]]))


def test_add_rejects_mismatched_metadatas_length(client):
    col = client.get_or_create_collection("c1", dim=2)
    with pytest.raises(ValueError):
        col.add(["a"], _unit_vectors([[1, 0]]), metadatas=[{"x": 1}, {"y": 2}])


# --------------------------------------------------------------------------
# query()
# --------------------------------------------------------------------------


def test_query_on_empty_collection_raises(client):
    col = client.get_or_create_collection("c1", dim=2)
    with pytest.raises(CollectionEmptyError):
        col.query(_unit_vectors([[1, 0]]))


def test_query_ranks_most_similar_first(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(
        ["right", "up", "down"],
        _unit_vectors([[1, 0], [0, 1], [0, -1]]),
    )
    [results] = col.query(_unit_vectors([[1, 0.01]]), n_results=3)
    assert [r.id for r in results] == ["right", "up", "down"]


def test_query_distance_is_zero_for_identical_vector(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a"], _unit_vectors([[1, 0]]))
    [results] = col.query(_unit_vectors([[1, 0]]))
    assert results[0].distance == pytest.approx(0.0, abs=1e-9)


def test_query_distance_is_two_for_opposite_vector(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a"], _unit_vectors([[1, 0]]))
    [results] = col.query(_unit_vectors([[-1, 0]]))
    assert results[0].distance == pytest.approx(2.0, abs=1e-9)


def test_query_respects_n_results(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b", "c"], _unit_vectors([[1, 0], [0.9, 0.1], [0, 1]]))
    [results] = col.query(_unit_vectors([[1, 0]]), n_results=1)
    assert len(results) == 1


def test_query_n_results_larger_than_collection_returns_all(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b"], _unit_vectors([[1, 0], [0, 1]]))
    [results] = col.query(_unit_vectors([[1, 0]]), n_results=50)
    assert len(results) == 2


def test_query_batch_of_queries_returns_one_result_list_per_query(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b"], _unit_vectors([[1, 0], [0, 1]]))
    results = col.query(_unit_vectors([[1, 0], [0, 1]]), n_results=1)
    assert len(results) == 2
    assert results[0][0].id == "a"
    assert results[1][0].id == "b"


def test_query_dimension_mismatch_raises(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a"], _unit_vectors([[1, 0]]))
    with pytest.raises(DimensionMismatchError):
        col.query(np.array([[1.0, 0.0, 0.0]]))


def test_query_where_filter_restricts_candidates(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(
        ["a", "b", "c"],
        _unit_vectors([[1, 0], [0.99, 0.01], [0.98, 0.02]]),
        metadatas=[{"doc_id": "x"}, {"doc_id": "y"}, {"doc_id": "y"}],
    )
    [results] = col.query(_unit_vectors([[1, 0]]), n_results=3, where={"doc_id": "y"})
    assert {r.id for r in results} == {"b", "c"}


def test_query_where_filter_with_no_matches_returns_empty_list(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a"], _unit_vectors([[1, 0]]), metadatas=[{"doc_id": "x"}])
    [results] = col.query(_unit_vectors([[1, 0]]), n_results=3, where={"doc_id": "nope"})
    assert results == []


def test_query_where_filter_multi_key_requires_all_to_match(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(
        ["a", "b"],
        _unit_vectors([[1, 0], [1, 0]]),
        metadatas=[{"doc_id": "x", "strategy": "s1"}, {"doc_id": "x", "strategy": "s2"}],
    )
    [results] = col.query(
        _unit_vectors([[1, 0]]), n_results=5, where={"doc_id": "x", "strategy": "s2"}
    )
    assert [r.id for r in results] == ["b"]


# --------------------------------------------------------------------------
# get()
# --------------------------------------------------------------------------


def test_get_all_without_ids_returns_every_record(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b"], _unit_vectors([[1, 0], [0, 1]]))
    assert {r.id for r in col.get()} == {"a", "b"}


def test_get_by_ids_returns_only_requested(client):
    col = client.get_or_create_collection("c1", dim=2)
    col.add(["a", "b", "c"], _unit_vectors([[1, 0], [0, 1], [1, 1]]))
    assert {r.id for r in col.get(["a", "c"])} == {"a", "c"}


# --------------------------------------------------------------------------
# collections are isolated from each other
# --------------------------------------------------------------------------


def test_two_collections_in_same_client_are_isolated(client):
    col1 = client.get_or_create_collection("c1", dim=2)
    col2 = client.get_or_create_collection("c2", dim=2)
    col1.add(["a"], _unit_vectors([[1, 0]]))
    assert col1.count() == 1
    assert col2.count() == 0


def test_delete_collection_removes_only_that_collection(client):
    col1 = client.get_or_create_collection("c1", dim=2)
    col2 = client.get_or_create_collection("c2", dim=2)
    col1.add(["a"], _unit_vectors([[1, 0]]))
    col2.add(["b"], _unit_vectors([[0, 1]]))
    client.delete_collection("c1")
    assert client.get_or_create_collection("c1", dim=2).count() == 0
    assert client.get_or_create_collection("c2").count() == 1


# --------------------------------------------------------------------------
# real persistence across process boundaries
# --------------------------------------------------------------------------


def test_persists_to_disk_and_reopens_in_same_process(tmp_path):
    db_path = tmp_path / "persist.sqlite3"
    client1 = ChromaLikeClient(db_path)
    col1 = client1.get_or_create_collection("c1", dim=2)
    col1.add(["a"], _unit_vectors([[1, 0]]), documents=["hello"])
    client1.close()

    client2 = ChromaLikeClient(db_path)
    col2 = client2.get_or_create_collection("c1")
    assert col2.count() == 1
    [record] = col2.get(["a"])
    assert record.document == "hello"
    client2.close()


def test_persists_across_separate_process_instances(tmp_path):
    """Real proof of persistence: writes from one real Python *process*,
    then reads back from a second, genuinely separate process (not just a
    second object in the same interpreter) — the same guarantee a real
    on-disk Chroma/FAISS index is expected to provide."""
    db_path = tmp_path / "cross_process.sqlite3"
    src_dir = Path(__file__).resolve().parents[1] / "src"

    writer_script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(src_dir)!r})
        from chroma_store import ChromaLikeClient
        import numpy as np
        client = ChromaLikeClient({str(db_path)!r})
        col = client.get_or_create_collection("c1", dim=2)
        col.add(["a"], np.array([[1.0, 0.0]]), documents=["from writer process"])
        client.close()
        """
    )
    # S603 false positive: `sys.executable` is this same interpreter and the
    # script text is a literal f-string built in-process from tmp_path and a
    # fixed template, not untrusted external input -- same justified-noqa
    # pattern as Milestone 13's README documents for its own git subprocess
    # calls.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", writer_script], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr

    reader_script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(src_dir)!r})
        from chroma_store import ChromaLikeClient
        client = ChromaLikeClient({str(db_path)!r})
        col = client.get_or_create_collection("c1")
        record = col.get(["a"])[0]
        print(record.document)
        client.close()
        """
    )
    result = subprocess.run(  # noqa: S603 -- same justification as the writer-process call above
        [sys.executable, "-c", reader_script], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "from writer process"


def test_context_manager_closes_connection(tmp_path):
    db_path = tmp_path / "ctx.sqlite3"
    with ChromaLikeClient(db_path) as client:
        client.get_or_create_collection("c1", dim=2)
    with pytest.raises(Exception):  # connection is closed by context exit
        client._conn.execute("SELECT 1")
