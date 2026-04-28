import os
from dataclasses import dataclass, field


def _parse_targets(raw: str) -> dict[str, str]:
    """Parse "name=url,name=url" into a mapping of service name to probe URL."""
    targets: dict[str, str] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        name, url = entry.split("=", 1)
        if name.strip() and url.strip():
            targets[name.strip()] = url.strip()
    return targets


@dataclass(frozen=True)
class TelemetrySettings:
    targets: dict[str, str] = field(default_factory=lambda: _parse_targets(os.getenv("TELEMETRY_TARGETS", "")))
    enabled: bool = os.getenv("TELEMETRY_ENABLED", "true").lower() == "true"
    interval_seconds: float = float(os.getenv("TELEMETRY_INTERVAL_SECONDS", "5"))
    probes_per_cycle: int = int(os.getenv("TELEMETRY_PROBES_PER_CYCLE", "3"))
    probe_timeout_seconds: float = float(os.getenv("TELEMETRY_PROBE_TIMEOUT_SECONDS", "3"))
    window_size: int = int(os.getenv("TELEMETRY_WINDOW_SIZE", "30"))
    min_samples: int = int(os.getenv("DETECTION_MIN_SAMPLES", "6"))
    error_rate_threshold: float = float(os.getenv("DETECTION_ERROR_RATE", "0.3"))
    critical_error_rate: float = float(os.getenv("DETECTION_CRITICAL_ERROR_RATE", "0.8"))
    latency_p95_threshold_ms: float = float(os.getenv("DETECTION_LATENCY_P95_MS", "1500"))
    unreachable_streak: int = int(os.getenv("DETECTION_UNREACHABLE_STREAK", "3"))
    cooldown_seconds: int = int(os.getenv("DETECTION_COOLDOWN_SECONDS", "180"))
    auto_create_incidents: bool = os.getenv("DETECTION_AUTO_INCIDENTS", "true").lower() == "true"


telemetry_settings = TelemetrySettings()
