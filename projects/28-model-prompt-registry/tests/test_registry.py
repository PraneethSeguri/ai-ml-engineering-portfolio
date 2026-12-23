"""Pure unit tests for `ModelVersionRegistry`'s resolution semantics -- no
cross-project imports, no real model/prompt artifacts, just the registry's
own correctness. `test_versioned_components.py` covers the real,
behavior-changing integration on top of this.
"""
from __future__ import annotations

import pytest
from registry import (
    DuplicateVersionError,
    ModelVersionRegistry,
    ReservedVersionAliasError,
    UnknownComponentError,
    UnknownVersionError,
)


@pytest.fixture
def registry() -> ModelVersionRegistry:
    return ModelVersionRegistry()


class TestRegisterBasics:
    def test_register_returns_a_populated_registered_version(self, registry):
        rv = registry.register("gen", "v1", {"n": 1}, description="first")
        assert rv.component == "gen"
        assert rv.version == "v1"
        assert rv.artifact == {"n": 1}
        assert rv.description == "first"
        assert rv.sequence == 1
        assert rv.registered_at  # real non-empty ISO timestamp string

    def test_sequence_numbers_increase_monotonically_per_component(self, registry):
        rv1 = registry.register("gen", "v1", 1)
        rv2 = registry.register("gen", "v2", 2)
        rv3 = registry.register("gen", "v3", 3)
        assert [rv1.sequence, rv2.sequence, rv3.sequence] == [1, 2, 3]

    def test_sequence_numbers_are_independent_per_component(self, registry):
        registry.register("gen", "v1", 1)
        other = registry.register("decomposer", "v1", "x")
        assert other.sequence == 1  # not 2 -- separate per-component counters

    def test_registering_duplicate_version_raises(self, registry):
        registry.register("gen", "v1", 1)
        with pytest.raises(DuplicateVersionError):
            registry.register("gen", "v1", 2)

    def test_registering_reserved_alias_as_a_version_id_raises(self, registry):
        with pytest.raises(ReservedVersionAliasError):
            registry.register("gen", "latest", 1)

    def test_list_versions_preserves_registration_order(self, registry):
        registry.register("gen", "v1", 1)
        registry.register("gen", "v3", 3)
        registry.register("gen", "v2", 2)
        assert registry.list_versions("gen") == ("v1", "v3", "v2")

    def test_list_components_reflects_every_registered_component(self, registry):
        registry.register("gen", "v1", 1)
        registry.register("decomposer", "v1", "x")
        assert set(registry.list_components()) == {"gen", "decomposer"}

    def test_history_returns_full_ordered_registered_version_records(self, registry):
        registry.register("gen", "v1", 1, description="first")
        registry.register("gen", "v2", 2, description="second")
        history = registry.history("gen")
        assert [h.version for h in history] == ["v1", "v2"]
        assert [h.description for h in history] == ["first", "second"]


class TestActiveVersionResolution:
    def test_first_registered_version_becomes_active_automatically(self, registry):
        registry.register("gen", "v1", "config-1")
        assert registry.get_active_version_id("gen") == "v1"
        assert registry.resolve("gen").version == "v1"

    def test_second_version_does_not_become_active_unless_requested(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2")  # activate=False (default)
        assert registry.get_active_version_id("gen") == "v1"
        assert registry.resolve("gen").version == "v1"

    def test_registering_with_activate_true_promotes_immediately(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2", activate=True)
        assert registry.get_active_version_id("gen") == "v2"
        assert registry.get("gen") == "config-2"

    def test_set_active_promotes_an_existing_older_or_newer_version(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2")
        registry.set_active("gen", "v2")
        assert registry.resolve("gen").version == "v2"

    def test_set_active_can_roll_back_to_a_previously_active_version(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2", activate=True)
        assert registry.resolve("gen").version == "v2"
        registry.set_active("gen", "v1")  # rollback
        assert registry.resolve("gen").version == "v1"
        assert registry.get("gen") == "config-1"

    def test_set_active_on_unregistered_version_raises_and_leaves_active_unchanged(self, registry):
        registry.register("gen", "v1", "config-1")
        with pytest.raises(UnknownVersionError):
            registry.set_active("gen", "v99")
        assert registry.get_active_version_id("gen") == "v1"


class TestLatestVersusActiveDivergence:
    """The core, real-world-relevant resolution guarantee this registry
    makes: `"latest"` always means "most recently registered," which is
    deliberately *not* the same thing as "active" the moment a new version
    is registered without being promoted -- exactly the divergence a real
    staging/production model-registry split is for."""

    def test_latest_matches_active_when_only_one_version_exists(self, registry):
        registry.register("gen", "v1", "config-1")
        assert registry.resolve("gen", "latest").version == "v1"
        assert registry.resolve("gen").version == "v1"

    def test_latest_diverges_from_active_after_an_unpromoted_registration(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2")  # not activated
        assert registry.resolve("gen", "latest").version == "v2"
        assert registry.resolve("gen").version == "v1"  # active still pinned to v1

    def test_latest_tracks_whichever_version_was_registered_most_recently(self, registry):
        registry.register("gen", "v1", 1)
        registry.register("gen", "v2", 2)
        registry.register("gen", "v3", 3)
        assert registry.resolve("gen", "latest").version == "v3"

    def test_promoting_latest_to_active_makes_them_agree_again(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2")
        registry.set_active("gen", registry.resolve("gen", "latest").version)
        assert registry.resolve("gen").version == registry.resolve("gen", "latest").version == "v2"


class TestExactVersionResolution:
    def test_resolve_by_exact_version_id_ignores_active_pointer(self, registry):
        registry.register("gen", "v1", "config-1")
        registry.register("gen", "v2", "config-2", activate=True)
        assert registry.resolve("gen", "v1").artifact == "config-1"
        assert registry.resolve("gen", "v2").artifact == "config-2"

    def test_get_is_a_thin_artifact_only_wrapper_around_resolve(self, registry):
        registry.register("gen", "v1", {"max_sentences": 3})
        assert registry.get("gen", "v1") == {"max_sentences": 3}
        assert registry.get("gen") == {"max_sentences": 3}


class TestErrorCases:
    def test_resolving_unknown_component_raises_unknown_component_error(self, registry):
        with pytest.raises(UnknownComponentError):
            registry.resolve("nonexistent")

    def test_resolving_unknown_exact_version_raises_unknown_version_error(self, registry):
        registry.register("gen", "v1", "config-1")
        with pytest.raises(UnknownVersionError) as exc_info:
            registry.resolve("gen", "v99")
        assert exc_info.value.known_versions == ("v1",)

    def test_resolving_latest_on_component_with_no_versions_raises(self, registry):
        # Can't actually happen via the public API (a component only exists
        # once it has >=1 version), but `resolve("x", "latest")` on a truly
        # unknown component still raises UnknownComponentError first, not a
        # confusing empty-tuple UnknownVersionError -- check ordering.
        with pytest.raises(UnknownComponentError):
            registry.resolve("nonexistent", "latest")

    def test_get_active_version_id_on_unknown_component_raises(self, registry):
        with pytest.raises(UnknownComponentError):
            registry.get_active_version_id("nonexistent")

    def test_list_versions_on_unknown_component_raises(self, registry):
        with pytest.raises(UnknownComponentError):
            registry.list_versions("nonexistent")
