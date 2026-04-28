"""Rolling per-service window of telemetry samples."""
from __future__ import annotations

import math
from collections import deque
from threading import Lock

from observability.prometheus import SERVICE_ERROR_RATE, SERVICE_LATENCY_P95, SERVICE_UP, TELEMETRY_SAMPLES
from telemetry.models import ServiceHealth, TelemetrySample
from telemetry.settings import telemetry_settings


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return ordered[rank]


class TelemetryStore:
    def __init__(self, window_size: int | None = None) -> None:
        self.window_size = window_size or telemetry_settings.window_size
        self._samples: dict[str, deque[TelemetrySample]] = {}
        self._lock = Lock()

    def add(self, sample: TelemetrySample) -> None:
        with self._lock:
            window = self._samples.setdefault(sample.service_name, deque(maxlen=self.window_size))
            window.append(sample)
        TELEMETRY_SAMPLES.labels(
            service=sample.service_name,
            outcome="failure" if sample.failed else "success",
        ).inc()
        self._export_gauges(sample.service_name)

    def window(self, service: str) -> list[TelemetrySample]:
        with self._lock:
            return list(self._samples.get(service, ()))

    def services(self) -> list[str]:
        with self._lock:
            return sorted(self._samples)

    def clear(self, service: str | None = None) -> None:
        with self._lock:
            if service:
                self._samples.pop(service, None)
            else:
                self._samples.clear()

    def health(self, service: str, active_incidents: int = 0) -> ServiceHealth:
        samples = self.window(service)
        latencies = [s.latency_ms for s in samples if s.reachable]
        failures = sum(1 for s in samples if s.failed)
        error_rate = failures / len(samples) if samples else 0.0
        last = samples[-1] if samples else None
        if not samples:
            status = "unknown"
        elif last and not last.reachable:
            status = "down"
        elif error_rate >= telemetry_settings.error_rate_threshold or (
            percentile(latencies, 95) >= telemetry_settings.latency_p95_threshold_ms
        ):
            status = "degraded"
        else:
            status = "healthy"
        return ServiceHealth(
            service_name=service,
            status=status,
            sample_count=len(samples),
            error_rate=round(error_rate, 3),
            latency_p95_ms=round(percentile(latencies, 95), 1),
            latency_avg_ms=round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
            last_status_code=last.status_code if last else None,
            last_error=last.error if last else None,
            last_seen=last.timestamp if last else None,
            active_incidents=active_incidents,
        )

    def _export_gauges(self, service: str) -> None:
        health = self.health(service)
        SERVICE_UP.labels(service=service).set(1 if health.status not in ("down", "unknown") else 0)
        SERVICE_ERROR_RATE.labels(service=service).set(health.error_rate)
        SERVICE_LATENCY_P95.labels(service=service).set(health.latency_p95_ms / 1000)


telemetry_store = TelemetryStore()
