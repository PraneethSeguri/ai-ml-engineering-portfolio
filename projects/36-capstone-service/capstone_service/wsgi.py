"""
Container entrypoint for Milestone 53 (Docker). Same split Project 01's
own `service/wsgi.py` established: `app.py`'s own `if __name__ ==
"__main__"` block binds `127.0.0.1` for local dev; this module binds
`0.0.0.0` so Docker's port mapping can actually reach the process inside
the container, and reads `PORT` from the environment (defaulting to 8010,
this project's own port -- distinct from Project 01's 8000, the Phase 2
RAG capstone's 8003, and the Phase 3 agent API's own port, so all four
could in principle run side by side on one host without colliding).
Reuses the exact same `create_app()` factory Milestone 53 built and
tested, so there is no divergence between the code under test and the
code that actually serves traffic in the container.
"""
from __future__ import annotations

import os

from capstone_service.app import create_app

flask_app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8010"))
    flask_app.run(host="0.0.0.0", port=port)  # noqa: S104 — intentional: this is
    # the container entrypoint (see module docstring); it must bind all interfaces
    # for Docker's port mapping to reach it. `app.py`'s own dev entrypoint binds
    # 127.0.0.1 instead, which is the one a bare-metal/local run actually uses.
