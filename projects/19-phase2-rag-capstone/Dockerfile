# Milestone 30 -- Phase 2 capstone deployment packaging.
#
# Honesty note (same discipline this repo applies to every AWS/GCP
# substitution): this account's sandbox has the `docker` CLI installed but
# no reachable Docker daemon (`docker pull` here fails with "connect:
# no such file or directory" -- checked directly, not assumed), so this
# Dockerfile and `docker-compose.yml` are written to be correct and ready
# to run on a machine with a real Docker daemon, but a real `docker build`
# has NOT been executed in this environment. The capstone itself is fully
# tested and verified by running the Flask dev server and the real test
# suite directly with `python3` (see README "How to run it") -- that is
# the real, verified path in this sandbox; this Dockerfile is the
# documented path for a machine that has Docker available.
#
# Context note: this image needs the *whole* portfolio repo as build
# context (not just this project directory), because every Phase 2
# project this capstone imports from (Milestones 02/06/07/08/09/13/15/18)
# lives as a sibling directory one level up -- exactly the cross-project
# import structure `capstone_access.py` documents. Build from the repo
# root:
#     docker build -f projects/19-phase2-rag-capstone/Dockerfile -t rag-capstone .
FROM python:3.11-slim

WORKDIR /app

# Only the packages this capstone's own dependency chain actually needs
# at runtime (scikit-learn/numpy for Milestone 8's embedder, Flask +
# Pydantic for the API, requests for the SQS client, Werkzeug for both
# the API's dev server and the SQS emulator's own server thread).
RUN pip install --no-cache-dir \
    flask==3.0.3 \
    pydantic==2.9.2 \
    scikit-learn==1.5.2 \
    numpy==2.1.2 \
    requests==2.32.3 \
    werkzeug==3.0.4

# Copy the whole portfolio (every sibling project this capstone imports
# from), not just this project directory.
COPY projects/ /app/projects/

WORKDIR /app/projects/19-phase2-rag-capstone/src

EXPOSE 8003

CMD ["python3", "app.py"]
