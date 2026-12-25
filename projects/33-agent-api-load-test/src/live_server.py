"""Milestone 44: a real, in-process HTTP server for the Milestone 40 agent
API, used to drive genuine load/stress tests over a real TCP socket.

Every prior API milestone in this repo (3/19/25/40) tests exclusively
through Flask's ``test_client()`` -- deliberately, since that's the right
tool for correctness tests (no sockets, no port management, fully
synchronous). But ``test_client()`` cannot answer this milestone's actual
question: "what latency/throughput does this API *really* deliver under
concurrent load?" ``test_client()`` calls the WSGI app directly in the
calling thread/process with no real socket, no real HTTP parsing, and no
real OS-level connection handling -- running many "requests" through it
concurrently measures Python thread-scheduling artifacts, not the API.

``LiveServer`` instead runs the real, unmodified Milestone 40 Flask app
(``agent_api_app.create_app()``) behind Werkzeug's real production-grade
dev server (``werkzeug.serving.make_server``, ``threaded=True``) bound to
a real localhost TCP port, in a background thread. A real ``requests``
client then talks real HTTP to it. This is the same app, same routes, same
rate limiter, same session store Milestone 40 ships -- nothing here is
reimplemented or mocked.
"""
from __future__ import annotations

import socket
import threading
import time
from types import TracebackType
from typing import Any

from agent_api_app import create_app
from werkzeug.serving import BaseWSGIServer, make_server


def _pick_free_port() -> int:
    """Binds an ephemeral port, reads back its number, then releases it.

    There's an inherent (tiny) race between this and the real bind done by
    ``make_server`` below, but it's the same technique the standard library
    itself documents for "give me a free port" and is reliable enough for a
    single-process local benchmark harness.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class LiveServer:
    """Context-manager wrapper: real Flask app + real Werkzeug dev server
    + real background thread, with a ``base_url`` ready for a real HTTP
    client the moment ``__enter__`` returns.

    Deliberately thin: all of the actual behavior under test (rate
    limiting, session handling, tracing, the planner/tools) is the real,
    unmodified Milestone 40/31-39 code -- this class only owns the
    socket/thread lifecycle needed to reach it over real HTTP.
    """

    def __init__(self, **create_app_kwargs: Any) -> None:
        self._create_app_kwargs = create_app_kwargs
        self._server: BaseWSGIServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url: str = ""
        self.app = None

    def __enter__(self) -> LiveServer:
        self.app = create_app(**self._create_app_kwargs)
        self.app.testing = False
        port = _pick_free_port()
        self._server = make_server("127.0.0.1", port, self.app, threaded=True)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self._wait_until_ready()
        return self

    def _wait_until_ready(self, timeout_seconds: float = 5.0) -> None:
        """Polls a real socket connect (not an HTTP request -- avoids
        pulling ``requests`` into this module's own dependency surface)
        until the listening socket actually accepts connections, so
        callers never race the server thread's startup."""
        deadline = time.monotonic() + timeout_seconds
        host, port = "127.0.0.1", self._server.server_port  # type: ignore[union-attr]
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((host, port), timeout=0.25):
                    return
            except OSError:
                time.sleep(0.01)
        raise RuntimeError(f"LiveServer did not start listening on {host}:{port} within {timeout_seconds}s")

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
