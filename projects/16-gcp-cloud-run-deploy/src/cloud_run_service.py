"""A from-scratch, real-semantics emulator of the parts of Google **Cloud
Run** this milestone needs: immutable revisions, traffic splitting across
them, concurrency-based autoscaling (including scale-to-zero), simulated
cold starts, and rollback. See this project's README ("Toolchain
substitution") for why this is built from scratch rather than against the
real service or the real ``google-cloud-run`` client.

This is deliberately *not* a renamed copy of Milestone 10's S3 emulator or
Milestone 26's SQS emulator. Cloud Run's actual operational model is a
different shape of problem from object storage or queueing: it is about
*how many copies of a running program exist right now*, which copy a given
HTTP request lands on, and how that number grows and shrinks under load --
none of which S3 or SQS have any notion of. The concepts modeled here,
with their real names:

- **Revision** -- an immutable, versioned deployment of a container image
  plus its configuration (concurrency, min/max instances, ...). Deploying
  never mutates a revision in place; it creates a new one. This matters
  for rollback: an old revision is still sitting there, still fully
  configured, until something deletes it.
- **Traffic split** -- a service doesn't point at "the latest revision";
  it holds a set of (revision, percentage) pairs that must sum to 100.
  This is what makes canary releases and rollback both one-line
  operations: change the split, don't redeploy.
- **Instance** -- one running copy of a revision's container. Cloud Run
  creates instances on demand as concurrent request volume exceeds what
  existing instances can absorb (bounded by each instance's
  ``concurrency`` setting), and removes instances that have been idle
  past a timeout -- all the way down to zero if ``min_instances`` is 0
  (real Cloud Run's "scale to zero" billing feature: pay nothing when
  nothing is running).
- **Cold start** -- the latency penalty of creating a brand-new instance
  (starting a process from nothing) versus reusing a warm one. Real Cloud
  Run cold starts range from under a second to several seconds depending
  on image size and language runtime; this emulator makes that an
  explicit, injectable, measurable delay so tests can assert it actually
  happens on first request and does *not* happen on a warm instance.
"""

from __future__ import annotations

import random
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class CloudRunError(Exception):
    """Base class for all emulator errors."""


class RevisionNotReadyError(CloudRunError):
    """Raised when a deploy's readiness probe never returns healthy."""


class InvalidTrafficSplitError(CloudRunError):
    """Raised when a traffic split doesn't reference ready revisions or
    doesn't sum to exactly 100."""


class NoReadyRevisionError(CloudRunError):
    """Raised when a request arrives but no revision holds any traffic."""


AppFactory = Callable[[], Any]
"""A zero-argument callable that builds and returns a fresh Flask app --
exactly Milestone 25's ``create_app`` signature. Called once per
*instance* (i.e. once per simulated container start), not once per
request -- the same relationship a real container image has to the
requests it serves."""


@dataclass
class RevisionConfig:
    """Deployment-time configuration for one revision -- the fields a real
    ``gcloud run deploy`` command controls with
    ``--concurrency``/``--min-instances``/``--max-instances``/``--timeout``.
    """

    concurrency: int = 1
    min_instances: int = 0
    max_instances: int = 5
    idle_timeout_seconds: float = 60.0
    cold_start_seconds: float = 0.2
    readiness_path: str = "/health"

    def __post_init__(self) -> None:
        if self.concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        if self.min_instances < 0:
            raise ValueError("min_instances must be >= 0")
        if self.max_instances < 1:
            raise ValueError("max_instances must be >= 1")
        if self.min_instances > self.max_instances:
            raise ValueError("min_instances cannot exceed max_instances")
        if self.idle_timeout_seconds <= 0:
            raise ValueError("idle_timeout_seconds must be > 0")
        if self.cold_start_seconds < 0:
            raise ValueError("cold_start_seconds must be >= 0")


@dataclass
class Instance:
    """One running copy of a revision's container."""

    instance_id: str
    revision_id: str
    started_at: float
    last_active_at: float
    in_flight: int = 0
    requests_served: int = 0


@dataclass
class Revision:
    """An immutable deployment. ``app`` is the already-built Flask app for
    this revision's *first* instance; later instances rebuild their own
    via ``app_factory`` to model each instance being an independent
    container process (so per-instance state, like an in-memory cache,
    does not leak across instances -- a real, intentional behavior
    difference real Cloud Run users hit in production)."""

    revision_id: str
    service_name: str
    app_factory: AppFactory
    config: RevisionConfig
    created_at: float
    status: str  # "ready" | "failed"
    failure_reason: str | None = None
    instances: dict[str, Instance] = field(default_factory=dict)
    apps_by_instance: dict[str, Any] = field(default_factory=dict)


@dataclass
class RouteResult:
    """The outcome of routing one simulated HTTP request."""

    status_code: int
    body: Any
    revision_id: str
    instance_id: str
    cold_start: bool
    latency_seconds: float


class CloudRunService:
    """Emulates one Cloud Run *service* (the ``gcloud run deploy
    SERVICE_NAME`` unit) -- a named thing with a history of revisions and
    a traffic split across some subset of them."""

    def __init__(
        self,
        service_name: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.service_name = service_name
        self._clock = clock
        self._sleep = sleep
        self._rng = rng if rng is not None else random.Random()  # noqa: S311 - traffic-split routing weights, not crypto
        self._lock = threading.Lock()
        self.revisions: dict[str, Revision] = {}
        self.traffic: dict[str, int] = {}  # revision_id -> percent, sums to 100
        self.deploy_history: list[str] = []  # revision_ids in deploy order

    # ------------------------------------------------------------------
    # Deployment
    # ------------------------------------------------------------------
    def deploy(
        self,
        app_factory: AppFactory,
        *,
        config: RevisionConfig | None = None,
        traffic_percent: int | None = 100,
    ) -> Revision:
        """Creates a new, immutable revision: builds its first container
        (calls ``app_factory()``), runs a readiness probe against
        ``config.readiness_path``, and -- only if that probe returns 2xx --
        marks it ready and (unless ``traffic_percent`` is ``None``, for a
        no-traffic "deploy but don't serve yet" revision) assigns it that
        percentage of traffic, shrinking existing revisions'
        percentages proportionally so the split always sums to 100.

        A failed readiness probe raises ``RevisionNotReadyError`` and
        leaves every existing revision's traffic untouched -- this is
        real Cloud Run behavior: a bad deploy never takes live traffic
        away from a known-good one.
        """
        cfg = config or RevisionConfig()
        revision_id = f"{self.service_name}-{uuid.uuid4().hex[:8]}"
        created_at = self._clock()

        app = app_factory()
        probe_ok, probe_detail = self._probe(app, cfg.readiness_path)

        revision = Revision(
            revision_id=revision_id,
            service_name=self.service_name,
            app_factory=app_factory,
            config=cfg,
            created_at=created_at,
            status="ready" if probe_ok else "failed",
            failure_reason=None if probe_ok else probe_detail,
        )

        if not probe_ok:
            with self._lock:
                self.revisions[revision_id] = revision
                self.deploy_history.append(revision_id)
            raise RevisionNotReadyError(
                f"revision {revision_id} failed readiness probe at "
                f"{cfg.readiness_path}: {probe_detail}"
            )

        with self._lock:
            self.revisions[revision_id] = revision
            self.deploy_history.append(revision_id)

            # Pre-warm min_instances immediately, same as real Cloud Run:
            # these instances exist before the first request and do not
            # pay the cold-start penalty.
            for _ in range(cfg.min_instances):
                self._spawn_instance_locked(revision, cold=False)

            if traffic_percent is not None:
                self._assign_traffic_locked(revision_id, traffic_percent)

        return revision

    def _probe(self, app: Any, path: str) -> tuple[bool, str | None]:
        try:
            client = app.test_client()
            resp = client.get(path)
        except Exception as exc:  # pragma: no cover - defensive
            return False, f"readiness probe raised {type(exc).__name__}: {exc}"
        if 200 <= resp.status_code < 300:
            return True, None
        return False, f"readiness probe returned HTTP {resp.status_code}"

    def _assign_traffic_locked(self, revision_id: str, percent: int) -> None:
        if not (0 <= percent <= 100):
            raise InvalidTrafficSplitError("traffic_percent must be 0..100")
        remaining = 100 - percent
        others = [r for r in self.traffic if r != revision_id]
        other_total = sum(self.traffic[r] for r in others)
        new_traffic: dict[str, int] = {}
        if percent > 0:
            new_traffic[revision_id] = percent
        if other_total > 0 and remaining > 0:
            allocated = 0
            for i, r in enumerate(others):
                if i == len(others) - 1:
                    share = remaining - allocated
                else:
                    share = round(remaining * self.traffic[r] / other_total)
                if share > 0:
                    new_traffic[r] = share
                allocated += share
        elif remaining > 0 and not others:
            # First-ever deploy with partial traffic: nothing else to
            # give the remainder to, so the new revision just gets less
            # than requested rather than inventing a phantom revision.
            new_traffic[revision_id] = percent
        self.traffic = {r: p for r, p in new_traffic.items() if p > 0}

    # ------------------------------------------------------------------
    # Traffic management
    # ------------------------------------------------------------------
    def update_traffic(self, splits: dict[str, int]) -> None:
        """Replaces the service's whole traffic split in one atomic call
        -- real ``gcloud run services update-traffic``. Every key must be
        a *ready* revision of this service, and values must sum to
        exactly 100."""
        with self._lock:
            if sum(splits.values()) != 100:
                raise InvalidTrafficSplitError(
                    f"traffic split must sum to 100, got {sum(splits.values())}"
                )
            for revision_id, percent in splits.items():
                if revision_id not in self.revisions:
                    raise InvalidTrafficSplitError(
                        f"unknown revision {revision_id!r}"
                    )
                if self.revisions[revision_id].status != "ready":
                    raise InvalidTrafficSplitError(
                        f"revision {revision_id!r} is not ready"
                    )
                if percent < 0:
                    raise InvalidTrafficSplitError("percentages must be >= 0")
            self.traffic = {r: p for r, p in splits.items() if p > 0}

    def rollback(self, revision_id: str) -> None:
        """Sends 100% of traffic to a specific (typically earlier) ready
        revision -- real ``gcloud run services update-traffic
        --to-revisions=REVISION=100``. The old "bad" revision is left in
        place, not deleted, exactly like real Cloud Run: rollback is a
        traffic-routing change, not a redeploy."""
        self.update_traffic({revision_id: 100})

    # ------------------------------------------------------------------
    # Request routing / autoscaling
    # ------------------------------------------------------------------
    def route(
        self,
        path: str,
        *,
        method: str = "GET",
        json: dict[str, Any] | None = None,
    ) -> RouteResult:
        """Routes one simulated request: picks a revision by the current
        traffic split, finds-or-creates an instance of it under that
        revision's concurrency/max-instances limits (paying the
        cold-start delay only when a new instance had to be created),
        executes the request against that instance's real Flask app, and
        reconciles idle instances for scale-down afterward."""
        with self._lock:
            if not self.traffic:
                raise NoReadyRevisionError(
                    f"service {self.service_name!r} has no revision holding traffic"
                )
            revision_id = self._pick_revision_locked()
            revision = self.revisions[revision_id]
            instance, cold = self._acquire_instance_locked(revision)
            instance.in_flight += 1

        start = self._clock()
        if cold:
            self._sleep(revision.config.cold_start_seconds)
        try:
            app = revision.apps_by_instance[instance.instance_id]
            client = app.test_client()
            if method.upper() == "GET":
                resp = client.get(path)
            elif method.upper() == "POST":
                resp = client.post(path, json=json)
            else:  # pragma: no cover - not needed by this project yet
                raise ValueError(f"unsupported method {method!r}")
            try:
                body = resp.get_json(silent=True)
            except Exception:  # pragma: no cover - defensive
                body = None
            status_code = resp.status_code
        finally:
            with self._lock:
                instance.in_flight -= 1
                instance.requests_served += 1
                instance.last_active_at = self._clock()
                self._reconcile_idle_instances_locked(revision)

        latency = self._clock() - start
        return RouteResult(
            status_code=status_code,
            body=body,
            revision_id=revision_id,
            instance_id=instance.instance_id,
            cold_start=cold,
            latency_seconds=latency,
        )

    def _pick_revision_locked(self) -> str:
        revision_ids = list(self.traffic.keys())
        weights = [self.traffic[r] for r in revision_ids]
        if len(revision_ids) == 1:
            return revision_ids[0]
        return self._rng.choices(revision_ids, weights=weights, k=1)[0]

    def _acquire_instance_locked(self, revision: Revision) -> tuple[Instance, bool]:
        cfg = revision.config
        for instance in revision.instances.values():
            if instance.in_flight < cfg.concurrency:
                return instance, False
        if len(revision.instances) >= cfg.max_instances:
            # Real Cloud Run queues the request behind existing instances
            # (bounded by a request timeout) rather than ever exceeding
            # max_instances. This emulator models the capacity ceiling by
            # forcing reuse of the least-loaded existing instance instead
            # of silently violating max_instances -- the same ceiling a
            # real operator relies on for cost control.
            least_loaded = min(
                revision.instances.values(), key=lambda inst: inst.in_flight
            )
            return least_loaded, False
        instance = self._spawn_instance_locked(revision, cold=True)
        return instance, True

    def _spawn_instance_locked(self, revision: Revision, *, cold: bool) -> Instance:
        now = self._clock()
        instance_id = f"{revision.revision_id}-i{uuid.uuid4().hex[:6]}"
        instance = Instance(
            instance_id=instance_id,
            revision_id=revision.revision_id,
            started_at=now,
            last_active_at=now,
        )
        revision.instances[instance_id] = instance
        # Each instance is an independently-built container: call the
        # factory again rather than sharing the revision's first app
        # object, so per-process state never leaks between instances.
        revision.apps_by_instance[instance_id] = revision.app_factory()
        return instance

    def _reconcile_idle_instances_locked(self, revision: Revision) -> None:
        cfg = revision.config
        now = self._clock()
        removable = [
            inst
            for inst in revision.instances.values()
            if inst.in_flight == 0
            and (now - inst.last_active_at) >= cfg.idle_timeout_seconds
        ]
        # Never scale below min_instances.
        keep_floor = cfg.min_instances
        current_count = len(revision.instances)
        for inst in removable:
            if current_count <= keep_floor:
                break
            del revision.instances[inst.instance_id]
            del revision.apps_by_instance[inst.instance_id]
            current_count -= 1

    def reconcile_now(self, revision_id: str) -> int:
        """Test/demo hook: force an idle-instance sweep for a revision
        without waiting for the next request, and return how many
        instances remain. Real Cloud Run runs this continuously in the
        background; tests instead control the injected clock and call
        this explicitly for determinism."""
        with self._lock:
            revision = self.revisions[revision_id]
            self._reconcile_idle_instances_locked(revision)
            return len(revision.instances)

    # ------------------------------------------------------------------
    # Introspection (``gcloud run revisions list`` / `services describe`)
    # ------------------------------------------------------------------
    def describe(self) -> dict[str, Any]:
        return {
            "service_name": self.service_name,
            "traffic": dict(self.traffic),
            "revisions": {
                rid: {
                    "status": rev.status,
                    "instance_count": len(rev.instances),
                    "min_instances": rev.config.min_instances,
                    "max_instances": rev.config.max_instances,
                    "concurrency": rev.config.concurrency,
                }
                for rid, rev in self.revisions.items()
            },
            "deploy_history": list(self.deploy_history),
        }
