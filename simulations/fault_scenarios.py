"""Fault injection scenarios exercised against the demo services.

Each scenario lists the faults to inject and the failure CascadeIQ is
expected to detect and attribute. payment-service calls auth-service on every
request, so faults in auth-service cascade into payment-service.
"""
from typing import Any

FAULT_SCENARIOS: dict[str, dict[str, Any]] = {
    "auth-outage": {
        "description": "auth-service returns 503 for every request; payment-service fails through its dependency",
        "faults": [{"service": "auth-service", "kind": "outage", "duration_seconds": 120}],
        "expected_root_service": "auth-service",
        "expected_impacted": ["payment-service"],
    },
    "auth-error-burst": {
        "description": "auth-service fails 60% of token verifications",
        "faults": [{"service": "auth-service", "kind": "error", "error_rate": 0.6, "duration_seconds": 120}],
        "expected_root_service": "auth-service",
        "expected_impacted": ["payment-service"],
    },
    "payment-latency": {
        "description": "payment-service responds 2.5s slower than normal",
        "faults": [{"service": "payment-service", "kind": "latency", "latency_ms": 2500, "duration_seconds": 120}],
        "expected_root_service": "payment-service",
        "expected_impacted": [],
    },
    "payment-errors": {
        "description": "payment-service returns 500 for 70% of payments",
        "faults": [{"service": "payment-service", "kind": "error", "error_rate": 0.7, "duration_seconds": 120}],
        "expected_root_service": "payment-service",
        "expected_impacted": [],
    },
}


def get_fault_scenario(name: str) -> dict[str, Any]:
    if name not in FAULT_SCENARIOS:
        raise ValueError(f"Unknown fault scenario: {name}")
    return FAULT_SCENARIOS[name]
