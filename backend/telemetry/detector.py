"""API failure detection over the rolling telemetry window."""
from __future__ import annotations

import logging

from telemetry.models import FailureDetection, TelemetrySample
from telemetry.settings import TelemetrySettings, telemetry_settings
from telemetry.store import percentile

logger = logging.getLogger(__name__)

SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
API_ERROR_RATE = "API_ERROR_RATE"
HIGH_LATENCY = "HIGH_LATENCY"


def _log_line(sample: TelemetrySample) -> str:
    level = "ERROR" if sample.failed else "WARN"
    status = "unreachable" if not sample.reachable else f"HTTP {sample.status_code}"
    line = (f"{sample.timestamp.isoformat()} {level} [{sample.service_name}] "
            f"{sample.endpoint} -> {status} in {sample.latency_ms:.0f}ms")
    if sample.error:
        line += f" error={sample.error}"
    if sample.trace_id:
        line += f" trace_id={sample.trace_id}"
    return line


def evaluate_window(
    service: str,
    samples: list[TelemetrySample],
    config: TelemetrySettings = telemetry_settings,
) -> FailureDetection | None:
    """Return the most severe failure signal in the window, or None if healthy."""
    if not samples:
        return None

    streak = samples[-config.unreachable_streak:]
    latencies = [s.latency_ms for s in samples if s.reachable]
    failures = [s for s in samples if s.failed]
    error_rate = len(failures) / len(samples)
    p95 = percentile(latencies, 95)
    trace_ids = [s.trace_id for s in failures if s.trace_id][:10]

    kind = severity = summary = None
    if len(streak) >= config.unreachable_streak and all(not s.reachable for s in streak):
        kind, severity = SERVICE_UNAVAILABLE, "CRITICAL"
        summary = f"{service} unreachable for {len(streak)} consecutive probes"
    elif len(samples) >= config.min_samples and error_rate >= config.error_rate_threshold:
        kind = API_ERROR_RATE
        severity = "CRITICAL" if error_rate >= config.critical_error_rate else "HIGH"
        summary = f"{service} API error rate {error_rate:.0%} over last {len(samples)} requests"
    elif len(latencies) >= config.min_samples and p95 >= config.latency_p95_threshold_ms:
        kind, severity = HIGH_LATENCY, "HIGH"
        summary = f"{service} p95 latency {p95:.0f}ms exceeds {config.latency_p95_threshold_ms:.0f}ms"

    if kind is None:
        return None

    status_counts: dict[str, int] = {}
    for sample in samples:
        key = "unreachable" if not sample.reachable else str(sample.status_code)
        status_counts[key] = status_counts.get(key, 0) + 1
    evidence = [
        f"error rate {error_rate:.0%} ({len(failures)}/{len(samples)} requests)",
        f"p95 latency {p95:.0f}ms",
        "status codes: " + ", ".join(f"{k}x{v}" for k, v in sorted(status_counts.items())),
    ]
    errors = sorted({s.error for s in failures if s.error})
    if errors:
        evidence.append("errors: " + "; ".join(errors[:3]))

    return FailureDetection(
        service_name=service,
        kind=kind,
        severity=severity,
        summary=summary,
        error_rate=round(error_rate, 3),
        latency_p95_ms=round(p95, 1),
        sample_count=len(samples),
        evidence=evidence,
        trace_ids=trace_ids,
    )


def detection_logs(samples: list[TelemetrySample], limit: int = 12) -> str:
    interesting = [s for s in samples if s.failed or s.latency_ms > 0][-limit:]
    return "\n".join(_log_line(s) for s in interesting)
