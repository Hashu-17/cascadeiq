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

check "frontend"            "/"                       'id="root"'
check "api health"          "/health"                 "healthy"
check "operations overview" "/api/ops/overview"       "incident_state_backend"
check "telemetry"           "/api/telemetry/services" "payment-service"
check "fault targets"       "/api/faults"             "auth-service"
echo "Smoke test passed for ${BASE_URL}"
