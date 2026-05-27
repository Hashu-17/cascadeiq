#!/usr/bin/env bash
# Verify a deployed CascadeIQ stack: UI, API, telemetry and fault targets.
# Usage: smoke_test.sh [base-url] [attempts]
set -euo pipefail

BASE_URL="${1:-http://localhost}"
ATTEMPTS="${2:-30}"

check() {
  local name="$1" path="$2" expect="$3" body
  for _ in $(seq 1 "$ATTEMPTS"); do
    if body="$(curl -fsS --max-time 5 "${BASE_URL}${path}" 2>/dev/null)" && grep -q "$expect" <<<"$body"; then
      echo "ok   ${name}"
      return 0
    fi
    sleep 4
  done
  echo "FAIL ${name} (${BASE_URL}${path})" >&2
  return 1
}

status() {
  local name="$1" method="$2" path="$3" expect="$4" code=""
  for _ in $(seq 1 "$ATTEMPTS"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X "$method" "${BASE_URL}${path}" || true)"
    if [ "$code" = "$expect" ]; then
      echo "ok   ${name} (HTTP ${code})"
      return 0
    fi
    sleep 4
  done
  echo "FAIL ${name}: expected HTTP ${expect}, got ${code:-none}" >&2
  return 1
}

check "frontend"            "/"                       'id="root"'
check "api health"          "/health"                 "healthy"
check "operations overview" "/api/ops/overview"       "incident_state_backend"
check "telemetry"           "/api/telemetry/services" "payment-service"
check "fault targets"       "/api/faults"             "auth-service"
# The dev stack has no Caddy, so only the deployed stack enforces this.
if [ "${CHECK_FAULT_AUTH:-1}" = "1" ]; then
  status "fault writes need auth" POST "/api/faults/auth-service" 401
fi
echo "Smoke test passed for ${BASE_URL}"
