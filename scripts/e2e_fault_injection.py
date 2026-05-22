#!/usr/bin/env python3
"""End-to-end fault injection check against a running CascadeIQ stack.

Injects an auth-service outage, then verifies that continuous telemetry
detects failures on auth-service and payment-service, that the failures are
correlated with auth-service as root cause, and that Prometheus and Jaeger
received the telemetry. Uses only the standard library.

Usage: python scripts/e2e_fault_injection.py [--api URL] [--prometheus URL] [--jaeger URL]
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def call(url, method="GET", body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode() or "null")


def wait_for(description, check, timeout, interval=3):
    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        try:
            result = check()
            if result:
                print(f"  ok: {description}")
                return result
        except (urllib.error.URLError, ConnectionError, ValueError, KeyError) as exc:
            last_error = exc
        time.sleep(interval)
    raise SystemExit(f"FAILED: {description} (last error: {last_error})")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--prometheus", default="http://localhost:9090")
    parser.add_argument("--jaeger", default="http://localhost:16686")
    parser.add_argument("--timeout", type=int, default=150)
    args = parser.parse_args()
    api = args.api.rstrip("/")

    print("1. Waiting for the stack")
    wait_for("backend healthy", lambda: call(f"{api}/health")["status"] == "healthy", args.timeout)
    wait_for("telemetry flowing for both services", lambda: {
        s["service_name"]: s for s in call(f"{api}/api/telemetry/services")
    }.keys() >= {"payment-service", "auth-service"}, args.timeout)

    print("2. Injecting auth-outage")
    result = call(f"{api}/api/faults/scenarios/auth-outage", method="POST")
    assert result["applied"][0]["fault"]["kind"] == "outage", result

    print("3. Waiting for detection, correlation and root cause")

    def detected_services():
        incidents = call(f"{api}/api/incidents/active")
        services = {i["service_name"] for i in incidents if i["incident_metadata"].get("source") == "telemetry"}
        return services if services >= {"auth-service", "payment-service"} else None

    wait_for("failures detected on auth-service and payment-service", detected_services, args.timeout)

    def correlated():
        clusters = call(f"{api}/api/correlations")
        return next((c for c in clusters if c["root_service"] == "auth-service"
                     and "payment-service" in c["impacted_services"]), None)

    cluster = wait_for("correlation attributes root cause to auth-service", correlated, 60)

    payment_id = next(i["incident_id"] for i in cluster["incidents"] if i["service_name"] == "payment-service")
    rca = call(f"{api}/api/incident/{payment_id}/rca")
    if not (rca["cascading"] and rca["root_cause_service"] == "auth-service"):
        raise SystemExit(f"FAILED: unexpected RCA {rca}")
    print(f"  ok: RCA -> {rca['root_cause']}")

    state = call(f"{api}/api/state/incidents")
    if state["backend"] != "redis" or state["count"] < 2:
        raise SystemExit(f"FAILED: Redis incident state not populated: {state}")
    print(f"  ok: Redis holds {state['count']} active incidents")

    print("4. Checking Prometheus and Jaeger")

    def prometheus_has(query):
        url = f"{args.prometheus}/api/v1/query?" + urllib.parse.urlencode({"query": query})
        return call(url)["data"]["result"]

    wait_for("Prometheus scraped detection metrics",
             lambda: prometheus_has('cascadeiq_failure_detections_total{service="auth-service"}'), 60)
    wait_for("Prometheus scraped demo service metrics", lambda: prometheus_has("demo_requests_total"), 60)
    wait_for("Jaeger received backend traces",
             lambda: call(f"{args.jaeger}/api/traces?service=cascadeiq-backend&limit=5")["data"], 60)
    wait_for("Jaeger received auth-service spans",
             lambda: call(f"{args.jaeger}/api/traces?service=auth-service&limit=5")["data"], 60)

    print("5. Clearing fault")
    call(f"{api}/api/faults/auth-service", method="DELETE")
    print("E2E fault injection scenario passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
