"""Small, fast, deterministic Flask app factories used by the unit tests
in this project instead of Milestone 25's real (multi-second-to-build)
RAG engines. ``test_real_rag_service_deploy.py`` is the one test file
that deploys the *real* Milestone 25 app, to prove the emulator works
against the actual production artifact, not just a stand-in.
"""

from __future__ import annotations

from flask import Flask, jsonify


def make_counting_app_factory(build_counter: list[int], *, healthy: bool = True):
    """Returns an ``AppFactory`` that increments ``build_counter[0]`` every
    time it is called (so tests can assert exactly how many container
    builds -- i.e. instance spawns -- happened) and serves a tiny app with
    ``/health`` and ``/work`` routes. Each call returns a *new* Flask app
    object with its own private per-instance counter, so tests can also
    prove that state doesn't leak across instances."""

    def factory():
        build_counter[0] += 1
        app = Flask(f"fake-app-{build_counter[0]}")
        app.config["REQUESTS_HANDLED"] = 0

        @app.get("/health")
        def health():
            if not healthy:
                return jsonify({"status": "unhealthy"}), 503
            return jsonify({"status": "ok"}), 200

        @app.get("/work")
        def work():
            app.config["REQUESTS_HANDLED"] += 1
            return (
                jsonify(
                    {
                        "status": "ok",
                        "instance_requests_handled": app.config["REQUESTS_HANDLED"],
                    }
                ),
                200,
            )

        @app.post("/echo")
        def echo():
            from flask import request

            return jsonify({"you_sent": request.get_json(silent=True)}), 200

        return app

    return factory
