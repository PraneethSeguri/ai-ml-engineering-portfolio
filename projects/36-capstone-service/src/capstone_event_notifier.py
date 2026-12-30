"""Milestone 54 -- GCP integration pass (2 of 2; see
`capstone_artifact_storage.py` for the AWS half): ties Milestone 31/42's
Pub/Sub + Cloud Function emulator pair into the capstone's own
`record_run_node`, so every served turn -- not only the Phase 3 agent
project's own turns, which is all Milestone 42 ever published to -- emits
a real, CloudEvent-shaped event that a real, invoked Cloud Function
consumes to maintain a durable, cross-process service-health rollup
(`reports/capstone_cloud_metrics.json`).

**The real gap this closes.** `CapstoneRunTracker` (Milestone 52) already
gives this project a durable, queryable *store* of every served turn
(SQLite + JSONL) -- but nothing in this project is *event-driven* about
it: no component reacts to a turn being served, the way a real production
system wires "a request was handled" to downstream consumers (a metrics
aggregator, an alerting rule, a billing meter) via a message bus rather
than by each consumer polling the same database. Milestone 31/42 already
built and tested exactly that event-driven machinery for the Phase 3
agent project specifically; this module is the same machinery, reused
unchanged, pointed at the capstone's own `record_run_node` instead.

**Deliberately reuses the Pub/Sub + Cloud Function *engine* classes
directly, not Milestone 42's own `PubSubEventTrigger` poller.** Milestone
42's `PubSubEventTrigger` is built for a standalone, asynchronous poller:
publish now, pull (and invoke the subscribed function) later, on its own
schedule, with ack-deadline/dead-letter machinery for a handler that might
not run for a while. This capstone serves synchronous HTTP request/
response turns (Milestone 53's `POST /chat`) -- there is no long-running
poller process for a dashboard metric to lag behind, and a metrics file
that only updated whenever some separate poller process next ran would be
a worse fit here than Milestone 42's own async-ingestion use case. This
module's `CapstoneEventNotifier.notify_turn` therefore publishes *and*
immediately pulls-and-invokes in the same call, using the emulator's own
`Topic`/`Subscription`/`CloudFunction` primitives directly -- the
dead-letter/redelivery machinery `PubSubEventTrigger` exists for is
consequently moot here (a message invoked in the same call that published
it never has a chance to expire before being pulled), so it is not
reimplemented, only the real documented nack-on-handler-failure behavior
is kept (see `notify_turn`'s own docstring).

**Loaded by file path, not a `sys.path` package import** -- same reason
`capstone_artifact_storage.py` gives for Milestone 4's `storage.py`:
this project's own `src/` is flat on `sys.path` (`tests/conftest.py`), and
`pubsub_emulator.py`/`cloud_function_emulator.py` are each fully
self-contained (no sibling-module imports within Milestone 31's own
project), so loading them directly by file path sidesteps any package-name
collision risk entirely.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M31_SRC = _PORTFOLIO_ROOT / "31-agent-gcp-event-pipeline" / "src"

DEFAULT_METRICS_PATH = _THIS_PROJECT_ROOT / "reports" / "capstone_cloud_metrics.json"
TOPIC_NAME = "capstone-turn-events"
SUBSCRIPTION_NAME = "capstone-turn-events-metrics-sub"
FUNCTION_NAME = "capstone_turn_metrics_aggregator"


def _load_module_from_path(module_name: str, path: Path) -> types.ModuleType:
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise ImportError(f"could not load {module_name!r} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_pubsub_module = _load_module_from_path("_m31_pubsub_emulator", _M31_SRC / "pubsub_emulator.py")
_cf_module = _load_module_from_path("_m31_cloud_function_emulator", _M31_SRC / "cloud_function_emulator.py")

PubSubBackend = _pubsub_module.PubSubBackend
CloudFunction = _cf_module.CloudFunction
CloudFunctionInvocationError = _cf_module.CloudFunctionInvocationError
build_cloud_event = _cf_module.build_cloud_event
decode_pubsub_message_data = _cf_module.decode_pubsub_message_data


@dataclass
class CloudMetricsSnapshot:
    """The running rollup `_aggregate_turn_event` maintains -- the kind of
    service-health tile a real monitoring dashboard would build from an
    event stream rather than a direct database query. Deliberately a
    *different*, cheaper view of the same underlying facts
    `CapstoneRunTracker.summary()` already answers from its own SQLite
    store (Milestone 52) -- this one exists to prove the event-driven path
    itself produces a correct, independent rollup, not to replace the
    tracker's own richer query surface (`get_runs_by_route`, `error_rate`,
    etc. remain the tracker's job)."""

    total_events: int = 0
    blocked_count: int = 0
    tool_failure_count: int = 0
    diagnosis_served_count: int = 0
    runs_by_route: dict[str, int] = field(default_factory=dict)
    total_latency_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_events": self.total_events,
            "blocked_count": self.blocked_count,
            "tool_failure_count": self.tool_failure_count,
            "diagnosis_served_count": self.diagnosis_served_count,
            "runs_by_route": dict(self.runs_by_route),
            "avg_latency_ms": (
                self.total_latency_ms / self.total_events if self.total_events else None
            ),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CloudMetricsSnapshot:
        snapshot = cls()
        snapshot.total_events = int(d.get("total_events", 0))
        snapshot.blocked_count = int(d.get("blocked_count", 0))
        snapshot.tool_failure_count = int(d.get("tool_failure_count", 0))
        snapshot.diagnosis_served_count = int(d.get("diagnosis_served_count", 0))
        snapshot.runs_by_route = dict(d.get("runs_by_route") or {})
        avg = d.get("avg_latency_ms")
        snapshot.total_latency_ms = (avg * snapshot.total_events) if avg is not None else 0.0
        return snapshot


class CapstoneEventNotifier:
    """One Pub/Sub topic + one pull subscription + one deployed Cloud
    Function, all in-process. Construction is cheap (pure Python objects,
    no server thread, no socket -- unlike the AWS half of this milestone,
    Pub/Sub's own emulator *is* the engine, with no separate HTTP
    transport layer to optionally skip), so one instance is safe to build
    per `CapstoneGraphDeps`, loading any metrics already persisted from a
    prior process so a restart doesn't silently reset the rollup to
    zero."""

    def __init__(self, metrics_path: Path | str = DEFAULT_METRICS_PATH) -> None:
        self.metrics_path = Path(metrics_path)
        self._backend = PubSubBackend()
        self._topic = self._backend.create_topic(TOPIC_NAME)
        self._subscription = self._topic.create_subscription(SUBSCRIPTION_NAME)
        self.metrics = self._load_metrics()
        self._function = CloudFunction(FUNCTION_NAME, self._aggregate_turn_event)

    def _load_metrics(self) -> CloudMetricsSnapshot:
        if self.metrics_path.is_file():
            try:
                return CloudMetricsSnapshot.from_dict(json.loads(self.metrics_path.read_text()))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                pass
        return CloudMetricsSnapshot()

    def _save_metrics(self) -> None:
        self.metrics_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.metrics_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(self.metrics.to_dict(), indent=2))
        tmp_path.replace(self.metrics_path)

    def _aggregate_turn_event(self, cloud_event: dict[str, Any]) -> None:
        """The deployed Cloud Function's own handler -- real signature:
        `handler(cloud_event) -> None` (`cloud_function_emulator.
        CloudFunction.invoke`). Decodes the real base64-encoded Pub/Sub
        message body (`decode_pubsub_message_data`, Milestone 42's own
        documented real-GCP gotcha) and folds one served turn's facts into
        the running `CloudMetricsSnapshot`, then persists it. Any
        exception raised here propagates out of `CloudFunction.invoke` as
        a `CloudFunctionInvocationError` -- a real delivery failure,
        exactly matching real Cloud Functions' documented behavior -- and
        `notify_turn` below reacts to that the same documented way
        Milestone 42's own `PubSubEventTrigger` does: `nack()`, then
        re-raise, never silently swallowed."""
        payload = json.loads(decode_pubsub_message_data(cloud_event))
        self.metrics.total_events += 1
        if payload.get("blocked"):
            self.metrics.blocked_count += 1
        if payload.get("tool_ok") is False:
            self.metrics.tool_failure_count += 1
        route = payload.get("route")
        if route == "diagnosis_request" and not payload.get("blocked") and payload.get("tool_ok", True):
            self.metrics.diagnosis_served_count += 1
        if route is not None:
            self.metrics.runs_by_route[route] = self.metrics.runs_by_route.get(route, 0) + 1
        self.metrics.total_latency_ms += float(payload.get("latency_ms", 0.0) or 0.0)
        self._save_metrics()

    def notify_turn(self, report: dict[str, Any]) -> None:
        """Publishes one served turn's report (the same dict shape
        `CapstoneRunTracker.log_run` accepts: `route`, `blocked`,
        `tool_ok`, optionally `latency_ms`) as a real Pub/Sub message, then
        pulls and invokes the metrics-aggregator Cloud Function against it
        synchronously -- see class docstring for why synchronous, not
        polled. Acks on success; on a handler failure, nacks first (the
        real, documented GCP mechanism for triggering redelivery -- see
        `_aggregate_turn_event`'s own docstring) and then re-raises, so a
        bug in the aggregator is never silently dropped."""
        data = json.dumps(report).encode("utf-8")
        self._topic.publish(data=data)
        pulled = self._subscription.pull(max_messages=1)
        for ack_id, message in pulled:
            cloud_event = build_cloud_event(
                message_id=message.message_id,
                data=message.data,
                attributes=message.attributes,
                publish_time=message.publish_time,
                subscription=self._subscription.name,
            )
            try:
                self._function.invoke(cloud_event)
            except CloudFunctionInvocationError:
                self._subscription.nack(ack_id)
                raise
            self._subscription.ack(ack_id)


def build_default_event_notifier() -> CapstoneEventNotifier:
    return CapstoneEventNotifier()
