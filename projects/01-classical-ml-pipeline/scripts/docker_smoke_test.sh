#!/usr/bin/env bash
# Milestone 4 — Docker smoke test.
#
# Builds the image, runs it as a real container, maps its port to the host,
# hits the real HTTP endpoints (not Flask's in-process test_client(), which
# Milestone 3's pytest suite already covers), checks Docker's own
# HEALTHCHECK reports "healthy", and tears the container down again.
#
# Usage:
#   ./scripts/docker_smoke_test.sh                        # normal machine, pulls python:3.13-slim
#   ./scripts/docker_smoke_test.sh portfolio-base:sandbox # this sandbox's locally-built substitute base
#     (see the BASE IMAGE NOTE at the top of ../Dockerfile for why that
#      substitute exists and how it was built)
#
# Exits non-zero and prints container logs on any failure.
set -euo pipefail

cd "$(dirname "$0")/.."

BASE_IMAGE="${1:-python:3.13-slim}"
IMAGE_TAG="classical-ml-pipeline:smoketest"
CONTAINER_NAME="cml-smoke-$$"
HOST_PORT="${2:-18000}"

cleanup() {
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "==> Building image (BASE_IMAGE=$BASE_IMAGE)..."
docker build --build-arg "BASE_IMAGE=$BASE_IMAGE" -t "$IMAGE_TAG" .

echo "==> Starting container..."
docker run -d --name "$CONTAINER_NAME" -p "${HOST_PORT}:8000" "$IMAGE_TAG" >/dev/null

echo "==> Waiting for the container to report healthy (up to 30s)..."
ok=0
for _ in $(seq 1 15); do
  status="$(docker inspect --format='{{.State.Health.Status}}' "$CONTAINER_NAME" 2>/dev/null || echo "unknown")"
  if [ "$status" = "healthy" ]; then
    ok=1
    break
  fi
  if [ "$status" = "unhealthy" ]; then
    break
  fi
  sleep 2
done

if [ "$ok" -ne 1 ]; then
  echo "FAIL: container did not become healthy. Logs:"
  docker logs "$CONTAINER_NAME" || true
  exit 1
fi
echo "Container is healthy."

echo "==> Hitting GET /health over real HTTP..."
health_body="$(curl -sf "http://127.0.0.1:${HOST_PORT}/health")"
echo "$health_body"
echo "$health_body" | grep -q '"status":"ok"' || { echo "FAIL: /health did not return status ok"; exit 1; }

echo "==> Hitting POST /predict over real HTTP with a real dataset row..."
predict_body="$(curl -sf -X POST "http://127.0.0.1:${HOST_PORT}/predict" \
  -H "Content-Type: application/json" \
  -d '{
  "mean radius": 17.99, "mean texture": 10.38, "mean perimeter": 122.8, "mean area": 1001.0,
  "mean smoothness": 0.1184, "mean compactness": 0.2776, "mean concavity": 0.3001,
  "mean concave points": 0.1471, "mean symmetry": 0.2419, "mean fractal dimension": 0.07871,
  "radius error": 1.095, "texture error": 0.9053, "perimeter error": 8.589, "area error": 153.4,
  "smoothness error": 0.006399, "compactness error": 0.04904, "concavity error": 0.05373,
  "concave points error": 0.01587, "symmetry error": 0.03003, "fractal dimension error": 0.006193,
  "worst radius": 25.38, "worst texture": 17.33, "worst perimeter": 184.6, "worst area": 2019.0,
  "worst smoothness": 0.1622, "worst compactness": 0.6656, "worst concavity": 0.7119,
  "worst concave points": 0.2654, "worst symmetry": 0.4601, "worst fractal dimension": 0.1189
}')"
echo "$predict_body"
echo "$predict_body" | grep -q '"predicted_label"' || { echo "FAIL: /predict did not return a prediction"; exit 1; }

echo "==> PASS: containerized service built, ran, and served real predictions over HTTP."
