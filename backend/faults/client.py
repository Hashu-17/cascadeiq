"""Drive fault injection endpoints exposed by the monitored services."""
from __future__ import annotations

import os
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from observability.prometheus import FAULT_INJECTIONS
from observability.tracing import inject_headers, span
from telemetry.settings import _parse_targets

FaultKind = Literal["error", "latency", "outage"]


class FaultSpec(BaseModel):
    kind: FaultKind
    error_rate: float = Field(1.0, ge=0, le=1)
    latency_ms: int = Field(0, ge=0, le=30000)
    duration_seconds: int = Field(120, ge=1, le=3600)


class FaultError(RuntimeError):
    pass


def fault_targets() -> dict[str, str]:
    return _parse_targets(os.getenv(
        "FAULT_TARGETS",
        "payment-service=http://payment-service:9001,auth-service=http://auth-service:9002",
    ))


def _base_url(service: str) -> str:
    targets = fault_targets()
    if service not in targets:
        raise KeyError(service)
    return targets[service].rstrip("/")


def _request(method: str, service: str, json: dict | None = None) -> dict:
    url = f"{_base_url(service)}/fault"
    with span(f"fault.{method.lower()}", **{"service.target": service}):
        try:
            response = httpx.request(method, url, json=json, headers=inject_headers(), timeout=5)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            raise FaultError(f"{service} fault endpoint unavailable: {exc}") from exc


def inject_fault(service: str, spec: FaultSpec) -> dict:
    result = _request("POST", service, spec.model_dump())
    FAULT_INJECTIONS.labels(service=service, kind=spec.kind).inc()
    return result


def clear_fault(service: str) -> dict:
    return _request("DELETE", service)


def get_fault(service: str) -> dict:
    return _request("GET", service)
