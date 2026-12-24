"""Milestone 42: a from-scratch emulator of a real **Google Cloud
Functions (2nd gen), Pub/Sub-triggered, CloudEvent-format** background
function -- the GCP counterpart to Milestone 41's AWS Lambda emulator
(``projects/30-agent-event-pipeline/src/lambda_emulator.py``).

Toolchain check (same discipline as every prior milestone): no
``functions-framework`` package installed and no network access to install
it (confirmed again this session). Built a real emulator instead.

Modeled as closely as is useful on the **real, documented** Cloud
Functions (2nd gen) Pub/Sub event contract rather than invented:

- A 2nd-gen Pub/Sub-triggered function receives a `CloudEvent
  <https://cloud.google.com/functions/docs/calling/pubsub#functions_calling_pubsub-python>`_
  whose ``.data`` is a dict shaped like
  ``{"message": {"data": "<base64>", "attributes": {...}, "messageId": "...",
  "publishTime": "..."}, "subscription": "..."}`` -- note the base64
  encoding of ``message.data``, which is a *real, documented, frequently
  interview-relevant gotcha*: Pub/Sub message bodies are opaque bytes, and
  Cloud Functions hands them to the function still base64-encoded exactly
  as Pub/Sub's own wire format carries them, unlike this repo's Lambda
  emulator (Milestone 41) whose SQS-sourced event body is already a plain
  string. This emulator reproduces that base64 step for real, and
  ``agent_turn_events_gcp.py`` (this milestone) decodes it explicitly so
  that gotcha is demonstrated, not glossed over.
- A real CloudEvent also carries ``id``/``source``/``type``/``time``
  attributes (the CloudEvents spec Google Cloud Functions implements) --
  modeled here as ``CloudEventContext``.
- Error handling: a 2nd-gen Pub/Sub-triggered Cloud Function that raises
  signals a *delivery failure* back to Pub/Sub (Cloud Functions does not
  swallow handler exceptions), which is exactly why this milestone's event
  source mapping (``pubsub_event_trigger.py``) explicitly ``nack()``\\ s on
  a handler exception rather than acking -- that is the real, documented
  mechanism by which a failing Cloud Function gets its triggering message
  redelivered (and eventually dead-lettered, if a dead letter policy is
  configured on the subscription).
"""
from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field


class CloudFunctionInvocationError(Exception):
    """Wraps a handler's original exception without losing it -- the same
    don't-swallow-the-cause discipline this repo already uses for
    ``LambdaInvocationError`` (Milestone 41) and ``SqsClientError``
    (Milestone 15)."""

    def __init__(self, function_name: str, original: Exception) -> None:
        self.function_name = function_name
        self.original = original
        super().__init__(f"{function_name} raised {type(original).__name__}: {original}")


@dataclass
class CloudEventContext:
    """The CloudEvents-spec envelope fields a real 2nd-gen Pub/Sub trigger
    attaches, separately from the Pub/Sub message payload itself (modeled
    in ``.data``)."""

    id: str
    source: str
    type: str = "google.cloud.pubsub.topic.v1.messagePublished"
    time: float = field(default_factory=time.time)


def decode_pubsub_message_data(cloud_event_data: dict) -> bytes:
    """Reverses the base64 encoding Pub/Sub-triggered Cloud Functions
    always apply to ``message.data`` -- see module docstring. Returns raw
    bytes; callers decode/parse further as needed (e.g. ``json.loads`` for
    a JSON payload)."""
    encoded = cloud_event_data["message"]["data"]
    return base64.b64decode(encoded)


@dataclass
class CloudFunctionStats:
    invocation_count: int = 0
    success_count: int = 0
    error_count: int = 0


class CloudFunction:
    """One deployed, 2nd-gen, Pub/Sub-triggered Cloud Function. ``handler``
    has the real signature such a function has: ``handler(cloud_event) ->
    None`` (a background/event function returns nothing; its result is
    whatever side effect it performs, exactly like a real Cloud
    Function)."""

    def __init__(self, name: str, handler: Callable[[dict], None]) -> None:
        self.name = name
        self.handler = handler
        self.stats = CloudFunctionStats()

    def invoke(self, cloud_event: dict) -> None:
        self.stats.invocation_count += 1
        try:
            self.handler(cloud_event)
        except Exception as exc:  # noqa: BLE001 - deliberately wraps any handler error
            self.stats.error_count += 1
            raise CloudFunctionInvocationError(self.name, exc) from exc
        self.stats.success_count += 1


class CloudFunctionRuntime:
    """Mirrors ``lambda_emulator.LambdaRuntime``'s role: a small registry
    so a pipeline can deploy/look-up functions by name rather than passing
    bare callables around."""

    def __init__(self) -> None:
        self._functions: dict[str, CloudFunction] = {}

    def deploy(self, name: str, handler: Callable[[dict], None]) -> CloudFunction:
        fn = CloudFunction(name, handler)
        self._functions[name] = fn
        return fn

    def get(self, name: str) -> CloudFunction:
        return self._functions[name]


def build_cloud_event(
    message_id: str,
    data: bytes,
    attributes: dict,
    publish_time: float,
    subscription: str,
    source: str = "//pubsub.googleapis.com/",
) -> dict:
    """Builds the real CloudEvent ``.data`` shape a Pub/Sub-triggered Cloud
    Function receives, base64-encoding the message body exactly as GCP
    does on the wire (see module docstring)."""
    return {
        "message": {
            "data": base64.b64encode(data).decode("ascii"),
            "attributes": dict(attributes),
            "messageId": message_id,
            "publishTime": publish_time,
        },
        "subscription": subscription,
        "_context": CloudEventContext(id=str(uuid.uuid4()), source=source),
    }
