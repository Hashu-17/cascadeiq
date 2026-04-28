from datetime import datetime, timedelta, timezone

from telemetry.detector import API_ERROR_RATE, HIGH_LATENCY, SERVICE_UNAVAILABLE, evaluate_window
from telemetry.models import TelemetrySample
from telemetry.settings import TelemetrySettings

CONFIG = TelemetrySettings(
    targets={},
    min_samples=4,
    error_rate_threshold=0.3,
    critical_error_rate=0.8,
    latency_p95_threshold_ms=1000,
    unreachable_streak=3,
)


def _samples(codes, latency=20.0, service="payment-service"):
    start = datetime.now(timezone.utc)
    return [
        TelemetrySample(service_name=service, endpoint="/api/pay", status_code=code,
                        latency_ms=latency, error=None if code and code < 500 else "boom",
                        timestamp=start + timedelta(seconds=i))
        for i, code in enumerate(codes)
    ]


def test_healthy_window_has_no_detection():
    assert evaluate_window("payment-service", _samples([200] * 10), CONFIG) is None


def test_error_rate_above_threshold_is_detected():
    detection = evaluate_window("payment-service", _samples([200, 500, 200, 502, 200, 200]), CONFIG)
    assert detection.kind == API_ERROR_RATE
    assert detection.severity == "HIGH"
    assert detection.error_rate == round(2 / 6, 3)


def test_near_total_failure_is_critical():
    detection = evaluate_window("payment-service", _samples([500] * 9 + [200]), CONFIG)
    assert detection.kind == API_ERROR_RATE
    assert detection.severity == "CRITICAL"


def test_unreachable_streak_is_service_unavailable():
    detection = evaluate_window("auth-service", _samples([200, 200, 0, 0, 0], service="auth-service"), CONFIG)
    assert detection.kind == SERVICE_UNAVAILABLE
    assert detection.severity == "CRITICAL"


def test_slow_responses_are_high_latency():
    detection = evaluate_window("payment-service", _samples([200] * 6, latency=2500), CONFIG)
    assert detection.kind == HIGH_LATENCY


def test_small_windows_do_not_trigger_error_rate():
    assert evaluate_window("payment-service", _samples([500, 500]), CONFIG) is None
