#!/usr/bin/env bash
# Deploy a CascadeIQ release on this host.
#
# Expects release.env next to this script (written by the Deploy workflow or
# copied from .env.example). Secrets are generated once into secrets.env and
# kept across releases. If the smoke test fails the previous release is restored.
#
# Optional environment: GHCR_USER and GHCR_TOKEN to pull private images.
set -euo pipefail

cd "$(dirname "$0")"
COMPOSE_FILE=docker-compose.prod.yml

if [ ! -f release.env ]; then
  echo "release.env is missing; copy .env.example to release.env and edit it" >&2
  exit 1
fi

if [ ! -f secrets.env ]; then
  echo "Generating secrets.env"
  umask 077
  {
    echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)"
    echo "GRAFANA_ADMIN_PASSWORD=$(openssl rand -hex 12)"
  } > secrets.env
fi

if ! grep -q '^ADMIN_PASSWORD=' secrets.env; then
  echo "ADMIN_PASSWORD=$(openssl rand -hex 12)" >> secrets.env
fi

cat secrets.env release.env > .env
set -a
# shellcheck disable=SC1091
. ./.env
set +a

compose() {
  docker compose -f "$COMPOSE_FILE" --env-file .env "$@"
}

if [ -n "${GHCR_TOKEN:-}" ]; then
  echo "$GHCR_TOKEN" | docker login "${IMAGE_REGISTRY:-ghcr.io}" -u "${GHCR_USER:-deploy}" --password-stdin
fi

# Caddy basic auth entry for fault injection writes (user: admin)
if [ ! -s admin.caddy ]; then
  umask 077
  hash="$(docker run --rm caddy:2.8-alpine caddy hash-password --plaintext "$ADMIN_PASSWORD")"
  echo "admin $hash" > admin.caddy
fi

previous_tag=""
if [ -f .current_tag ]; then
  previous_tag="$(cat .current_tag)"
fi

echo "Deploying ${IMAGE_TAG} to ${DEPLOY_ENVIRONMENT} (previous: ${previous_tag:-none})"
compose pull --quiet
compose up -d --remove-orphans

if [ "${AI_ENABLED:-false}" = "true" ]; then
  compose exec -T ollama ollama pull "${LANGGRAPH_MODEL:-qwen2.5:7b}" || echo "Model pull failed; heuristic analysis stays active"
fi

status=0
if bash smoke_test.sh "http://127.0.0.1:${SMOKE_PORT:-8088}"; then
  echo "$IMAGE_TAG" > .current_tag
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ${IMAGE_TAG} ok" >> releases.log
  docker image prune -f >/dev/null
  echo "Deployed ${IMAGE_TAG}"
else
  status=1
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ${IMAGE_TAG} failed" >> releases.log
  if [ -n "$previous_tag" ] && [ "$previous_tag" != "$IMAGE_TAG" ]; then
    echo "Smoke test failed; rolling back to ${previous_tag}" >&2
    sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=${previous_tag}/" release.env
    cat secrets.env release.env > .env
    compose up -d --remove-orphans
  fi
  compose ps
  compose logs --tail=80 backend frontend || true
fi

if [ -n "${GHCR_TOKEN:-}" ]; then
  docker logout "${IMAGE_REGISTRY:-ghcr.io}" >/dev/null || true
fi
exit "$status"
