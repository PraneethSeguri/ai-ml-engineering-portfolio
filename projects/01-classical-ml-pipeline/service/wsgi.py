"""
Container entrypoint for Milestone 4 (Docker).

Separate from ``app.py``'s own ``if __name__ == "__main__"`` block (which
binds to 127.0.0.1 for local development) so that running inside a
container, where the service must listen on all interfaces for Docker's
port mapping to reach it, doesn't change local-dev behaviour at all.
Reuses the exact same ``create_app()`` factory Milestone 3 built and
tested, so there is no divergence between the code under test and the
code that actually serves traffic in the container.
"""
from __future__ import annotations

import os

from service.app import create_app

flask_app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    flask_app.run(host="0.0.0.0", port=port)  # noqa: S104 — intentional: this is
    # the container entrypoint (see module docstring); it must bind all interfaces
    # for Docker's port mapping to reach it. `app.py`'s own dev entrypoint binds
    # 127.0.0.1 instead, which is the one a bare-metal/local run actually uses.
