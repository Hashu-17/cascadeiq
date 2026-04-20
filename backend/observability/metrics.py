from collections import Counter
from threading import Lock

from observability.prometheus import HTTP_LATENCY, HTTP_REQUESTS

_lock = Lock()
_requests = Counter()
_durations: list[float] = []
_MAX_DURATIONS = 5000


def record_request(route: str, duration_ms: float, status_code: int, method: str = "GET") -> None:
    with _lock:
        _requests[f"{status_code}:{route}"] += 1
        _durations.append(duration_ms)
        if len(_durations) > _MAX_DURATIONS:
            del _durations[: len(_durations) - _MAX_DURATIONS]
    HTTP_REQUESTS.labels(method=method, route=route, status=str(status_code)).inc()
    HTTP_LATENCY.labels(method=method, route=route).observe(duration_ms / 1000)


def snapshot_metrics() -> dict:
    with _lock:
        average = sum(_durations) / len(_durations) if _durations else 0.0
        return {
            "requests": dict(_requests),
            "request_count": sum(_requests.values()),
            "average_duration_ms": round(average, 2),
        }
