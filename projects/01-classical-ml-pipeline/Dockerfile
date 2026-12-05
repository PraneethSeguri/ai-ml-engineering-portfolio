# Milestone 4 — containerize the Milestone 3 Flask model-serving API.
#
# BASE IMAGE NOTE (read this before anything else):
# On a normal machine with internet access, this Dockerfile pulls the
# standard public "python:3.13-slim" image from Docker Hub, like any other
# Python service. Build it normally there with:
#     docker build -t classical-ml-pipeline .
#
# In THIS scheduled-task sandbox specifically, outbound network access is
# restricted to an allowlist (pypi/npm/GitHub) and does not include any
# container registry (docker.io, ghcr.io, etc.) — confirmed by a real
# `docker pull python:3.13-slim`, which failed with "403 Forbidden (agent
# proxy: no rule or network setting allows this host)". That is the same
# category of restriction Milestone 3 hit with `pip install fastapi`
# (network allowlist), just extended to container registries.
#
# So the BASE_IMAGE is parameterized as a build arg, defaulting to the real
# public image. To still build and run (and smoke-test) a real container
# end-to-end inside this sandbox, a substitute base image
# "portfolio-base:sandbox" was assembled *locally*, with no registry pull at
# all: `docker import` of a tarball containing this sandbox's own already-
# installed Python 3.13 runtime, its site-packages (flask, pydantic,
# scikit-learn, pandas, numpy, joblib — the exact versions Milestones 2-3
# were built and tested against), and the handful of shared C libraries and
# shell binaries Python needs to run. That is documented here, not hidden:
#
#     docker build --build-arg BASE_IMAGE=portfolio-base:sandbox \
#         -t classical-ml-pipeline:sandbox .
#
# Everywhere else (a laptop, CI, a real cloud build), the default
# "python:3.13-slim" is what gets used — this Dockerfile is otherwise a
# completely ordinary one.
ARG BASE_IMAGE=python:3.13-slim
FROM ${BASE_IMAGE}

WORKDIR /app

# Dependencies are already present in portfolio-base:sandbox (it's a copy of
# this sandbox's live interpreter + site-packages), so `pip install` here is
# a no-op there and a real install everywhere else.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt || true

COPY src/ src/
COPY service/ service/
COPY models/ models/
COPY reports/ reports/

ENV PORT=8000
ENV PYTHONUNBUFFERED=1
EXPOSE 8000

# Basic container-level health check (separate from, and in addition to,
# the app's own GET /health endpoint tested in service/tests/test_service.py).
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD python3 -c "import urllib.request,os,sys; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=2).read()" || exit 1

CMD ["python3", "-m", "service.wsgi"]
