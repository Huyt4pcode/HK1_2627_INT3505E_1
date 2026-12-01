#!/usr/bin/env bash
set -euo pipefail

IMAGE="${1:?Image is required}"
CONTAINER_NAME="${CONTAINER_NAME:-flask-api}"
HOST_PORT="${HOST_PORT:-8000}"

docker pull "$IMAGE"

if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  OLD_IMAGE="$(docker inspect --format '{{.Config.Image}}' "$CONTAINER_NAME" || true)"
  docker rm -f "$CONTAINER_NAME"
fi

docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  -p "${HOST_PORT}:8000" \
  "$IMAGE"

for _ in $(seq 1 30); do
  if curl --fail --silent "http://127.0.0.1:${HOST_PORT}/healthz" >/dev/null; then
    exit 0
  fi
  sleep 2
done

docker rm -f "$CONTAINER_NAME"
if [[ -n "${OLD_IMAGE:-}" ]]; then
  docker run -d \
    --name "$CONTAINER_NAME" \
    --restart unless-stopped \
    -p "${HOST_PORT}:8000" \
    "$OLD_IMAGE"
fi
exit 1
