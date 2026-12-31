"""Milestone 55 -- a real, in-process HTTP server for *this project's own*
``capstone_service.app.create_app()``, used to drive genuine load/stress
tests over a real TCP socket.

This is the same ``LiveServer`` shape Milestone 44 built for the Phase 3
agent API (``projects/33-agent-api-load-test/src/live_server.py``): every
prior capstone test (``test_service.py`` included) exercises the real
Flask app exclusively through ``test_client()`` -- deliberately, since
that's the right tool for correctness tests (no sockets, no port
management, fully synchronous). But ``test_client()`` cannot answer this
milestone's actual question: "what latency/throughput does the real
capstone HTTP API deliver under concurrent load?" ``test_client()`` calls
the WSGI app directly in the calling thread/process with no real socket,
no real HTTP parsing, and no real OS-level connection handling.

``CapstoneLiveServer`` instead runs the real, unmodified Milestone 53
Flask app (``capstone_service.app.create_app()``) behind Werkzeug's real
production-grade dev server (``werkzeug.serving.make_server``,
``threaded=True``) bound to a real localhost TCP port, in a background
thread. A real ``requests`` client then talks real HTTP to it -- same app,
same routes, same rate limiter, same graph Milestone 53 ships.

**Isolation, not reuse of the production side-effect files.** Milestone
53/54's own tests already accept a few real writes to this project's
on-disk ``reports/`` files as a known side effect of running the test
suite (the repo-wide "Regenerate Project 01/04/05 report artifacts"
precedent). A load test firing hundreds of real requests is a different
order of magnitude -- it would flood ``reports/capstone_runs.db`` and
``reports/capstone_cloud_metrics.json`` with synthetic benchmark rows
rather than real served-turn history. So this server always builds its
own ``CapstoneGraphDeps`` with a ``tmp_path``-backed ``CapstoneRunTracker``
(the same isolation ``test_service.py``'s own ``deps`` fixture already
uses), ``verify_artifact_backup=False`` (skips the AWS-half S3 round trip
-- a one-time startup check, not something concurrent load tells us
anything new about), and ``event_notifier=None`` (skips the GCP-half
Pub/Sub publish entirely -- same reasoning). Every other dependency
(``rag_tool``, ``diagnosis_tool``, ``conversational_agent``,
``component_registry``) is the real, unmodified default -- this is still
the real capstone graph answering real questions, just without writing
synthetic rows into the production run log.
"""
from __future__ import annotations

import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import TracebackType

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SRC_ROOT = _PROJECT_ROOT / "src"
for _p in (_PROJECT_ROOT, _SRC_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from capstone_graph import CapstoneGraphDeps  # noqa: E402
from capstone_run_tracker import CapstoneRunTracker  # noqa: E402
from capstone_service.app import create_app  # noqa: E402
from tracer import Tracer  # noqa: E402
from werkzeug.serving import BaseWSGIServer, make_server  # noqa: E402


def build_isolated_deps(tmp_dir: Path) -> CapstoneGraphDeps:
    """Builds one real ``CapstoneGraphDeps`` (real RAG pipeline, real
    trained classifier, real agent/planning layer) with only its
    side-effecting storage swapped for isolated, ``tmp_dir``-backed
    stand-ins -- see this module's own docstring for why."""
    return CapstoneGraphDeps(
        tracer=Tracer(),
        run_tracker=CapstoneRunTracker(
            db_path=tmp_dir / "capstone_runs.db",
            jsonl_path=tmp_dir / "capstone_runs.jsonl",
        ),
        verify_artifact_backup=False,
        event_notifier=None,
    )


def _pick_free_port() -> int:
    """Binds an ephemeral port, reads back its number, then releases it --
    the same free-port technique Milestone 44's own ``live_server.py``
    uses (documented there as reliable enough for a single-process local
    benchmark harness, inherent tiny bind race included)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class CapstoneLiveServer:
    """Context-manager wrapper: one real, isolated ``CapstoneGraphDeps`` +
    the real Flask app built around it + a real Werkzeug dev server in a
    background thread, with ``base_url`` ready the moment ``__enter__``
    returns.
    """

    def __init__(
        self,
        *,
        rate_limit_max_requests: int = 100_000,
        rate_limit_window_seconds: float = 60.0,
    ) -> None:
        self._rate_limit_max_requests = rate_limit_max_requests
        self._rate_limit_window_seconds = rate_limit_window_seconds
        self._tmp_dir_ctx: tempfile.TemporaryDirectory | None = None
        self._server: BaseWSGIServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url: str = ""
        self.app = None
        self.deps: CapstoneGraphDeps | None = None

    def __enter__(self) -> CapstoneLiveServer:
        self._tmp_dir_ctx = tempfile.TemporaryDirectory(prefix="capstone_load_test_")
        tmp_dir = Path(self._tmp_dir_ctx.name)

        self.deps = build_isolated_deps(tmp_dir)
        self.app = create_app(
            deps=self.deps,
            rate_limit_max_requests=self._rate_limit_max_requests,
            rate_limit_window_seconds=self._rate_limit_window_seconds,
        )
        self.app.testing = False

        port = _pick_free_port()
        self._server = make_server("127.0.0.1", port, self.app, threaded=True)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self._wait_until_ready()
        return self

    def _wait_until_ready(self, timeout_seconds: float = 10.0) -> None:
        """Polls a real socket connect (not an HTTP request) until the
        listening socket actually accepts connections, so callers never
        race the server thread's startup -- same technique as Milestone
        44's own ``live_server.py``."""
        deadline = time.monotonic() + timeout_seconds
        host, port = "127.0.0.1", self._server.server_port  # type: ignore[union-attr]
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((host, port), timeout=0.25):
                    return
            except OSError:
                time.sleep(0.01)
        raise RuntimeError(
            f"CapstoneLiveServer did not start listening on {host}:{port} within {timeout_seconds}s"
        )

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._server is not None:
            self._server.shutdown()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        if self.deps is not None:
            self.deps.rag_tool.close()
        if self._tmp_dir_ctx is not None:
            self._tmp_dir_ctx.cleanup()


__all__ = ["CapstoneLiveServer", "build_isolated_deps"]
