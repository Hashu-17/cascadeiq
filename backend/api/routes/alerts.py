"""Receives Prometheus Alertmanager webhooks and keeps the recent alerts."""
from collections import deque
from datetime import datetime, timezone
from threading import Lock

from fastapi import APIRouter
from pydantic import BaseModel, Field

from observability.prometheus import ALERTS_RECEIVED

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

_recent: deque[dict] = deque(maxlen=100)
_lock = Lock()


class AlertmanagerAlert(BaseModel):
    status: str
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: str | None = None
    endsAt: str | None = None
    fingerprint: str | None = None


class AlertmanagerPayload(BaseModel):
    status: str = "firing"
    receiver: str | None = None
    alerts: list[AlertmanagerAlert] = Field(default_factory=list)


@router.post("/webhook")
def receive_alerts(payload: AlertmanagerPayload) -> dict:
    received_at = datetime.now(timezone.utc).isoformat()
    with _lock:
        for alert in payload.alerts:
            ALERTS_RECEIVED.labels(
                alertname=alert.labels.get("alertname", "unknown"),
                severity=alert.labels.get("severity", "none"),
                status=alert.status,
            ).inc()
            _recent.appendleft({
                "alertname": alert.labels.get("alertname", "unknown"),
                "service": alert.labels.get("service"),
                "severity": alert.labels.get("severity"),
                "status": alert.status,
                "summary": alert.annotations.get("summary"),
                "starts_at": alert.startsAt,
                "received_at": received_at,
            })
    return {"received": len(payload.alerts)}


@router.get("")
def list_alerts(limit: int = 50) -> dict:
    with _lock:
        alerts = list(_recent)[: max(1, min(limit, 100))]
    return {"count": len(alerts), "alerts": alerts}


def clear_alerts() -> None:
    with _lock:
        _recent.clear()
