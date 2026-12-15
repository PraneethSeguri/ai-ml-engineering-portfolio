"""Tests for the generic `SqliteCache` primitive -- the one piece every
other test file in this project builds on."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlite_cache import CacheStats, SqliteCache  # noqa: E402


def test_get_on_empty_cache_is_a_real_miss():
    cache = SqliteCache()
    found, value = cache.get("missing-key")
    assert found is False
    assert value is None
    assert cache.stats() == CacheStats(hits=0, misses=1)


def test_set_then_get_is_a_real_hit_with_the_same_value():
    cache = SqliteCache()
    cache.set("k1", {"vector": [0.1, 0.2, 0.3], "label": "doc-001"})
    found, value = cache.get("k1")
    assert found is True
    assert value == {"vector": [0.1, 0.2, 0.3], "label": "doc-001"}


def test_set_overwrites_an_existing_key_rather_than_erroring():
    cache = SqliteCache()
    cache.set("k1", "first")
    cache.set("k1", "second")
    found, value = cache.get("k1")
    assert found is True
    assert value == "second"
    assert cache.count() == 1  # overwrite, not a second row


def test_get_or_compute_skips_compute_fn_on_hit():
    cache = SqliteCache()
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        return "expensive result"

    first_value, first_hit = cache.get_or_compute("q1", compute)
    second_value, second_hit = cache.get_or_compute("q1", compute)

    assert first_hit is False
    assert second_hit is True
    assert first_value == second_value == "expensive result"
    # The real proof this milestone requires: the expensive function was
    # only ever actually invoked once, even though get_or_compute was
    # called twice with the same key.
    assert calls["n"] == 1


def test_get_or_compute_calls_compute_fn_again_for_a_different_key():
    cache = SqliteCache()
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        return calls["n"]

    value_a, _ = cache.get_or_compute("a", compute)
    value_b, _ = cache.get_or_compute("b", compute)

    assert value_a == 1
    assert value_b == 2
    assert calls["n"] == 2


def test_contains_reflects_real_cache_state():
    cache = SqliteCache()
    assert cache.contains("k1") is False
    cache.set("k1", "v")
    assert cache.contains("k1") is True


def test_count_tracks_distinct_keys_only():
    cache = SqliteCache()
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("a", 3)  # overwrite, not a new row
    assert cache.count() == 2


def test_clear_resets_rows_and_stats():
    cache = SqliteCache()
    cache.set("a", 1)
    cache.get("a")  # a hit
    cache.get("missing")  # a miss
    cache.clear()
    assert cache.count() == 0
    assert cache.stats() == CacheStats(hits=0, misses=0)


def test_stats_hit_rate_is_computed_correctly():
    cache = SqliteCache()
    cache.set("a", 1)
    cache.get("a")  # hit
    cache.get("a")  # hit
    cache.get("b")  # miss
    stats = cache.stats()
    assert stats.hits == 2
    assert stats.misses == 1
    assert stats.total == 3
    assert round(stats.hit_rate, 4) == round(2 / 3, 4)


def test_stats_hit_rate_is_zero_with_no_calls_at_all():
    cache = SqliteCache()
    stats = cache.stats()
    assert stats.total == 0
    assert stats.hit_rate == 0.0


def test_real_persistence_across_a_close_and_reopen(tmp_path):
    db_path = str(tmp_path / "cache.sqlite3")

    cache1 = SqliteCache(db_path)
    cache1.set("persisted-key", {"value": 42})
    cache1.close()

    # A genuinely new SqliteCache object, new sqlite3 connection, same file
    # on disk -- proves this is real cross-process-shaped persistence, not
    # an in-memory dict that happens to survive because the object wasn't
    # garbage collected.
    cache2 = SqliteCache(db_path)
    found, value = cache2.get("persisted-key")
    assert found is True
    assert value == {"value": 42}
    cache2.close()


def test_in_memory_cache_does_not_persist_across_instances():
    cache1 = SqliteCache(":memory:")
    cache1.set("k", "v")
    cache1.close()

    cache2 = SqliteCache(":memory:")
    found, _ = cache2.get("k")
    assert found is False
    cache2.close()


def test_context_manager_closes_the_connection(tmp_path):
    db_path = str(tmp_path / "cache.sqlite3")
    with SqliteCache(db_path) as cache:
        cache.set("k", "v")
    # Connection is closed; a fresh one against the same file still reads
    # the committed row back.
    cache2 = SqliteCache(db_path)
    found, value = cache2.get("k")
    assert found is True
    assert value == "v"
    cache2.close()


def test_values_support_nested_json_types():
    cache = SqliteCache()
    value = {
        "answer": "Overfitting happens when...",
        "sources": ["doc-001", "doc-002"],
        "grounded": True,
        "score": 0.9375,
        "context_chunks": [{"doc_id": "doc-001", "distance": 0.12}],
    }
    cache.set("rich-value", value)
    found, retrieved = cache.get("rich-value")
    assert found is True
    assert retrieved == value
