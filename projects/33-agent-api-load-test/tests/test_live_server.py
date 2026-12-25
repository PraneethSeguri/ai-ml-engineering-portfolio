"""Tests for `LiveServer` itself: does it really bind a real socket, serve
real HTTP, and clean up its background thread afterward. Uses cheap fake
tools (not the real RAG pipeline) since these tests are about the
server/socket/thread lifecycle, not about agent behavior.
"""
from __future__ import annotations

import socket

import requests
from conversational_api_access import CalculatorTool, MultiToolPlanner
from live_server import LiveServer
from tools import RagQueryTool, ToolResult


class FakeFastRagTool:
    """`MultiToolPlanner` requires a spec for both tools at construction
    time (it raises `ValueError` otherwise -- discovered by this project's
    own first draft of this test), but building the real `RagQueryTool`
    (which builds Milestone 25's real RAG pipeline) is unnecessary and
    slow for tests that never route a question to it. Reuses the real
    `RagQueryTool.spec` unchanged (so the planner's tool-name/schema
    checks see the real contract) with a trivial `call()` that never
    touches the real pipeline.
    """

    spec = RagQueryTool.spec

    def call(self, arguments: dict) -> ToolResult:
        return ToolResult(tool_name=self.spec.name, arguments=arguments, ok=True, output={"answer": "fake"})


def _fast_tools():
    # Cheap, non-RAG-building tool pair -- these tests are about the
    # server/socket/thread lifecycle, not about real RAG answers.
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: FakeFastRagTool(),
    }


def test_live_server_serves_real_http_on_a_real_port():
    with LiveServer(tools=_fast_tools()) as server:
        assert server.base_url.startswith("http://127.0.0.1:")
        response = requests.get(f"{server.base_url}/health", timeout=5)
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_live_server_picks_a_different_free_port_each_time():
    with LiveServer(tools=_fast_tools()) as first:
        with LiveServer(tools=_fast_tools()) as second:
            assert first.base_url != second.base_url
            # Both must be independently live at the same time.
            assert requests.get(f"{first.base_url}/health", timeout=5).ok
            assert requests.get(f"{second.base_url}/health", timeout=5).ok


def test_live_server_shuts_down_cleanly_and_releases_the_port():
    with LiveServer(tools=_fast_tools()) as server:
        base_url = server.base_url
        port = int(base_url.rsplit(":", 1)[1])

    # After the context manager exits, the server thread must have
    # stopped -- proven by a real socket connection attempt now failing,
    # not by inspecting internal thread state.
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            connected = True
    except OSError:
        connected = False
    assert not connected


def test_live_server_passes_through_rate_limit_configuration():
    """A sanity check that `LiveServer`'s `**create_app_kwargs` genuinely
    reach the real `create_app` -- not hardcoded or dropped -- by
    configuring a limit of exactly 1 request and observing a real second
    request get rate-limited.
    """
    with LiveServer(
        tools=_fast_tools(),
        rate_limit_max_requests=1,
        rate_limit_window_seconds=60.0,
    ) as server:
        first = requests.post(f"{server.base_url}/sessions", timeout=5)
        second = requests.post(f"{server.base_url}/sessions", timeout=5)

    assert first.status_code == 201
    assert second.status_code == 429
