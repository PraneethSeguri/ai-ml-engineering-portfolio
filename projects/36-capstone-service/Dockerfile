# Milestone 53 -- capstone deployment packaging: build and run the whole
# capstone service with one command.
#
# Build from the REPO ROOT (not this directory), because this capstone's
# own `capstone_access.py`/`diagnosis_tool.py` import a dozen sibling
# projects as flat `src/` modules (Milestones 9, 20-23, 25-28, 32, 34) plus
# Project 01's own `service`/`src` packages -- the exact same
# whole-portfolio-as-build-context need Milestone 30's
# `projects/19-phase2-rag-capstone/Dockerfile` already documented for a
# smaller dependency set. From the repo root:
#
#     docker build -f projects/36-capstone-service/Dockerfile \
#         -t capstone-service .
#     docker run -p 8010:8010 capstone-service
#
# or, more conveniently, `docker compose -f
# projects/36-capstone-service/docker-compose.yml up --build` from the
# repo root (see that file).
#
# HONESTY NOTE (same discipline Milestone 4's and Milestone 30's own
# Dockerfiles already apply): this scheduled-task sandbox has the `docker`
# CLI installed but, confirmed directly with `docker info`, no reachable
# Docker daemon (`dial unix /var/run/docker.sock: connect: no such file or
# directory`) and no registry access (outbound network here is allowlisted
# to pypi/npm/GitHub only, not docker.io/ghcr.io). So this Dockerfile and
# `docker-compose.yml` are written to be correct and ready to run on a
# machine with a real Docker daemon, but `docker build`/`docker compose up`
# have NOT been executed against a real daemon in this environment. What
# HAS been verified for real, in this sandbox, is everything this
# Dockerfile's own `CMD` ultimately runs: `python3 -m pytest tests/ -q`
# (92/92 passing, including the new `tests/test_service.py` HTTP-layer
# suite) and the real Flask dev server
# (`python3 -m capstone_service.wsgi`) serving real HTTP traffic -- see
# README "How to run it" for that real, verified path, and
# `scripts/docker_smoke_test.sh` for the script that would additionally
# verify the containerized path end-to-end the moment a real Docker
# daemon is available (identical in spirit to Milestone 4's own
# `scripts/docker_smoke_test.sh`, which *could* run here because Project
# 01 alone needed no sibling-project build context trick).
FROM python:3.13-slim

WORKDIR /app

# Only the packages this capstone's real, exercised dependency chain
# actually needs at runtime -- pinned to the exact versions this sandbox
# built and tested against (see PROGRESS.md's Milestone 53 entry):
# flask/pydantic/werkzeug for this project's own + Project 01's + every
# reused sibling project's API layer, pandas/numpy/scikit-learn/joblib for
# Project 01's classifier (DiagnosisTool) and Milestone 9's RAG embedder.
RUN pip install --no-cache-dir \
    flask==3.1.3 \
    pydantic==2.13.5 \
    werkzeug==3.1.9 \
    pandas==3.0.5 \
    numpy==2.5.3 \
    scikit-learn==1.9.1 \
    joblib==1.6.0

# The whole portfolio, not just this project directory -- every sibling
# project `capstone_access.py`/`diagnosis_tool.py` import from at runtime
# must be present on disk at the exact relative paths those modules
# resolve via `Path(__file__).resolve().parents[1].parent / "<sibling>"`.
COPY projects/ /app/projects/

WORKDIR /app/projects/36-capstone-service

ENV PORT=8010
ENV PYTHONUNBUFFERED=1
EXPOSE 8010

# Mirrors Milestone 4's own container-level health check, pointed at this
# project's real `GET /health` (which reports `component_versions`, not
# just `status`, so a healthy response also proves the capstone's registry
# resolved correctly at startup, not only that Flask is listening).
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request,os,sys; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8010\")}/health', timeout=3).read()" || exit 1

CMD ["python3", "-m", "capstone_service.wsgi"]
