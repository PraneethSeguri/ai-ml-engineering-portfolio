"""Milestone 39: a lightweight, local model/prompt version registry.

**The real problem this solves:** every agent built in Milestones 31-38
hardcodes its "model" choices at construction time -- `ExtractiveAnswerGenerator
(max_sentences=3, min_similarity=0.08)` in Milestone 8, a fixed tuple of
"and"-opener words baked directly into Milestone 36's `task_decomposer.py`.
That's fine for a single, never-changing deployment, but it is exactly the
gap a real MLOps model registry (MLflow Model Registry, SageMaker Model
Registry, a simple internal Postgres table -- the concept is universal) is
built to close: when you tune a model/prompt and want a *second*, improved
version to exist side-by-side with the one already serving traffic, you need
somewhere to register both, a stable way to ask for "whatever is currently
active" without the caller needing to know the version id, an explicit way
to promote a new version to active, and an explicit, instant way to roll
back if the new version turns out worse -- all without redeploying code.

**What this module is, concretely:** `ModelVersionRegistry` is a small,
dependency-free, in-memory store of `(component, version) -> artifact`
pairs, each with real metadata (a real wall-clock registration timestamp,
a monotonic per-component sequence number, a human description), plus one
mutable "active version" pointer per component. The *hard, tested part* is
resolution semantics, because a registry that can only do exact-version
lookup isn't actually serving the "which version should I use right now"
question an agent asks at runtime. Three independent resolution modes are
supported, deliberately kept distinct rather than collapsed into one
default, because they answer three different real questions:

1. **Exact version** (`resolve(component, "v1")`) -- "give me precisely
   this version, and fail loudly if it doesn't exist." Used for
   reproducing a specific past run, or A/B-testing two named versions
   side-by-side.
2. **Active** (`resolve(component, version=None)`) -- "give me whatever is
   currently promoted to serve traffic." This is what a production caller
   should use by default. It is a pinned pointer, not "whatever was
   registered last" -- registering a new version does **not** silently
   change what active callers get, exactly like a real model registry's
   "staging vs. production" stage separation. Promoting (`set_active`) is
   the one explicit action that changes it, and is just as explicit an
   action as demoting/rolling back to an older version.
3. **Latest** (`resolve(component, "latest")`) -- "give me whatever was
   registered most recently, regardless of what's promoted to active."
   Useful for testing a brand-new version before promoting it. `"latest"`
   and `"active"` deliberately diverge the moment a new version is
   registered without `activate=True` -- the test suite pins exactly this
   divergence down, because collapsing the two is the single most common
   real-world model-registry bug (a new model silently going live the
   moment someone registers it).

Nothing here is specific to machine-learning "models" in the neural-network
sense -- the exact same registry versions the rule-based `answer_generator`
config from Milestone 8 and the heuristic decomposer word-list "prompt" from
Milestone 36 (see `component_versions.py`), which is the honest, accurate
scope for a toolchain with no hosted/installable LLM: a model-and-prompt
*version registry*, not a neural-network training/serving system.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

#: Reserved alias: cannot be used as a real version id, because `resolve()`
#: uses the literal string `"latest"` to mean "most recently registered" --
#: allowing a real version to be *named* "latest" would make that meaning
#: ambiguous (does `"latest"` mean the alias, or the version literally
#: called that?).
_RESERVED_VERSION_ALIASES = ("latest",)


class RegistryError(Exception):
    """Base class for every error this module raises."""


class UnknownComponentError(RegistryError, KeyError):
    """Raised when a component name was never registered at all."""

    def __init__(self, component: str) -> None:
        super().__init__(f"no component named {component!r} has any registered version")
        self.component = component


class UnknownVersionError(RegistryError, KeyError):
    """Raised when a component exists but the requested version does not."""

    def __init__(self, component: str, version: str, known_versions: tuple[str, ...]) -> None:
        super().__init__(
            f"component {component!r} has no version {version!r} "
            f"(known versions: {', '.join(known_versions) or '(none)'})"
        )
        self.component = component
        self.version = version
        self.known_versions = known_versions


class DuplicateVersionError(RegistryError, ValueError):
    """Raised by `register()` if `(component, version)` is already taken.

    A registry that silently overwrote an existing version on re-registration
    would break the one guarantee an "exact version" resolution makes: that
    asking for `"v1"` today and `"v1"` next week returns the same artifact.
    A genuinely new artifact always gets a genuinely new version id.
    """

    def __init__(self, component: str, version: str) -> None:
        super().__init__(
            f"component {component!r} already has a version {version!r} registered "
            "-- register the change under a new version id instead of overwriting one"
        )
        self.component = component
        self.version = version


class ReservedVersionAliasError(RegistryError, ValueError):
    """Raised by `register()` if the caller tries to register a real version
    under a name this module reserves for a resolution alias (see
    `_RESERVED_VERSION_ALIASES`)."""

    def __init__(self, version: str) -> None:
        super().__init__(
            f"{version!r} is a reserved resolution alias, not a real version id "
            "-- pick a different version id (e.g. 'v2', '2026-12-22', a content hash)"
        )
        self.version = version


@dataclass(frozen=True)
class RegisteredVersion:
    """One immutable, registered `(component, version)` entry."""

    component: str
    version: str
    artifact: Any
    description: str
    registered_at: str  # ISO-8601 UTC timestamp, real wall clock
    sequence: int  # monotonic per-component registration order, 1-based


@dataclass
class _ComponentState:
    versions: dict[str, RegisteredVersion] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)  # registration order
    active: str | None = None
    next_sequence: int = 1


class ModelVersionRegistry:
    """An in-memory registry of versioned model/prompt artifacts.

    Thread-safety is intentionally out of scope (matching every other
    "lightweight, local" tool in this repo, e.g. Milestone 5's experiment
    tracker and Milestone 13's cache) -- this is a single-process registry
    used by one agent process at a time, not a shared multi-writer service.
    """

    def __init__(self) -> None:
        self._components: dict[str, _ComponentState] = {}

    def register(
        self,
        component: str,
        version: str,
        artifact: Any,
        *,
        description: str = "",
        activate: bool = False,
    ) -> RegisteredVersion:
        """Register a new, immutable `(component, version)` artifact.

        The very first version ever registered for a component always
        becomes that component's active version automatically -- a
        component with versions but no active pointer at all would make
        `resolve(component, version=None)` fail even though exactly one
        reasonable answer exists, which would be a needless footgun on the
        most common case (a component with exactly one version). Every
        version after the first only becomes active if `activate=True` is
        passed explicitly.
        """
        if version in _RESERVED_VERSION_ALIASES:
            raise ReservedVersionAliasError(version)

        state = self._components.setdefault(component, _ComponentState())
        if version in state.versions:
            raise DuplicateVersionError(component, version)

        registered = RegisteredVersion(
            component=component,
            version=version,
            artifact=artifact,
            description=description,
            registered_at=datetime.now(UTC).isoformat(),
            sequence=state.next_sequence,
        )
        state.versions[version] = registered
        state.order.append(version)
        state.next_sequence += 1

        if activate or state.active is None:
            state.active = version

        return registered

    def set_active(self, component: str, version: str) -> None:
        """Promote (or roll back to) an already-registered version as the
        component's active version. Raises `UnknownVersionError` if that
        exact version was never registered -- you cannot activate something
        that doesn't exist, including `"latest"` (an alias, not a version)."""
        self._require_registered_version(component, version)
        self._components[component].active = version

    def get_active_version_id(self, component: str) -> str:
        """The version id currently promoted to active for `component`."""
        state = self._require_component(component)
        if state.active is None:
            # Unreachable via the public API today (register() always sets
            # an active version for the first registration), but kept as an
            # explicit, honest guard rather than an unchecked assumption --
            # a future caller that manipulates `_components` directly (e.g.
            # a test fixture) should get a clear error, not a silent `None`
            # propagating into a `self._versions[None]` KeyError downstream.
            raise UnknownVersionError(component, "<active>", tuple(state.order))
        return state.active

    def resolve(self, component: str, version: str | None = None) -> RegisteredVersion:
        """Resolve `component`/`version` to a `RegisteredVersion` record.

        - `version=None` (the default): the component's current **active**
          version.
        - `version="latest"`: the most **recently registered** version,
          regardless of which one is active.
        - any other `version`: that **exact** version, or `UnknownVersionError`.
        """
        state = self._require_component(component)

        if version is None:
            return state.versions[self.get_active_version_id(component)]

        if version == "latest":
            if not state.order:
                raise UnknownVersionError(component, "latest", ())
            return state.versions[state.order[-1]]

        return self._require_registered_version(component, version)

    def get(self, component: str, version: str | None = None) -> Any:
        """Convenience wrapper around `resolve()` that returns just the
        artifact, for callers that don't need the metadata."""
        return self.resolve(component, version).artifact

    def list_versions(self, component: str) -> tuple[str, ...]:
        """Every version id registered for `component`, oldest first."""
        return tuple(self._require_component(component).order)

    def list_components(self) -> tuple[str, ...]:
        """Every component name with at least one registered version."""
        return tuple(self._components.keys())

    def history(self, component: str) -> tuple[RegisteredVersion, ...]:
        """The full, ordered `RegisteredVersion` history for `component`,
        oldest first -- useful for an audit log / "what changed and when."
        """
        state = self._require_component(component)
        return tuple(state.versions[v] for v in state.order)

    # -- internal helpers -----------------------------------------------

    def _require_component(self, component: str) -> _ComponentState:
        state = self._components.get(component)
        if state is None:
            raise UnknownComponentError(component)
        return state

    def _require_registered_version(self, component: str, version: str) -> RegisteredVersion:
        state = self._require_component(component)
        registered = state.versions.get(version)
        if registered is None:
            raise UnknownVersionError(component, version, tuple(state.order))
        return registered
