import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vector_index import (  # noqa: E402
    DimensionMismatchError,
    IndexEmptyError,
    VectorIndex,
)


def _unit(v: list[float]) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64)
    return arr / np.linalg.norm(arr)


def test_add_and_search_returns_exact_match_first():
    index = VectorIndex(dim=2)
    a = _unit([1.0, 0.0])
    b = _unit([0.0, 1.0])
    c = _unit([0.9, 0.1])
    index.add(["a", "b", "c"], np.vstack([a, b, c]))

    results = index.search(a, top_k=3)

    assert results[0].doc_id == "a"
    assert results[0].score == pytest.approx(1.0, abs=1e-9)
    # c is closer to a than b is (less orthogonal), so c should rank above b.
    assert [r.doc_id for r in results] == ["a", "c", "b"]


def test_search_respects_top_k():
    index = VectorIndex(dim=2)
    vectors = np.vstack([_unit([1.0, i * 0.01]) for i in range(10)])
    index.add([f"doc{i}" for i in range(10)], vectors)

    results = index.search(_unit([1.0, 0.0]), top_k=3)

    assert len(results) == 3


def test_search_on_empty_index_raises():
    index = VectorIndex(dim=4)
    with pytest.raises(IndexEmptyError):
        index.search(np.array([1.0, 0.0, 0.0, 0.0]), top_k=1)


def test_add_rejects_wrong_dimension():
    index = VectorIndex(dim=3)
    with pytest.raises(DimensionMismatchError):
        index.add(["a"], np.array([[1.0, 0.0]]))


def test_add_rejects_non_unit_vectors():
    index = VectorIndex(dim=2)
    with pytest.raises(ValueError, match="not L2-normalized"):
        index.add(["a"], np.array([[3.0, 4.0]]))  # norm 5, not 1


def test_add_rejects_mismatched_lengths():
    index = VectorIndex(dim=2)
    with pytest.raises(ValueError, match="doc_ids length"):
        index.add(["a", "b"], np.array([_unit([1.0, 0.0])]))


def test_add_rejects_duplicate_doc_ids():
    index = VectorIndex(dim=2)
    index.add(["a"], np.array([_unit([1.0, 0.0])]))
    with pytest.raises(ValueError, match="duplicate doc_id"):
        index.add(["a"], np.array([_unit([0.0, 1.0])]))


def test_metadata_is_returned_with_results():
    index = VectorIndex(dim=2)
    index.add(["a"], np.array([_unit([1.0, 0.0])]), metadata=[{"category": "animals"}])

    results = index.search(_unit([1.0, 0.0]), top_k=1)

    assert results[0].metadata == {"category": "animals"}


def test_save_and_load_roundtrips_exact_search_results(tmp_path):
    index = VectorIndex(dim=3)
    vectors = np.vstack([_unit([1.0, 0.0, 0.0]), _unit([0.0, 1.0, 0.0]), _unit([0.0, 0.0, 1.0])])
    index.add(["x", "y", "z"], vectors, metadata=[{"i": 0}, {"i": 1}, {"i": 2}])

    save_dir = tmp_path / "index"
    index.save(save_dir)
    loaded = VectorIndex.load(save_dir)

    assert len(loaded) == len(index)
    before = index.search(_unit([1.0, 0.1, 0.0]), top_k=3)
    after = loaded.search(_unit([1.0, 0.1, 0.0]), top_k=3)
    assert [r.doc_id for r in before] == [r.doc_id for r in after]
    assert [r.score for r in before] == pytest.approx([r.score for r in after])
    assert [r.metadata for r in after] == [{"i": 0}, {"i": 1}, {"i": 2}]


def test_len_reflects_number_of_added_vectors():
    index = VectorIndex(dim=2)
    assert len(index) == 0
    index.add(["a", "b"], np.vstack([_unit([1.0, 0.0]), _unit([0.0, 1.0])]))
    assert len(index) == 2
