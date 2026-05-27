import os

from fastapi import APIRouter, HTTPException

from ai.settings import settings
from incident_state import incident_state
from telemetry.collector import collector

router = APIRouter(prefix="/api", tags=["operations"])


@router.get("/state/incidents")
def live_incident_state(service: str | None = None) -> dict:
    records = incident_state.list_active(service)
    return {"backend": incident_state.backend, "count": len(records), "incidents": records}


@router.get("/state/incidents/{incident_id}")
def live_incident(incident_id: str) -> dict:
    record = incident_state.get(incident_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Incident not in live state")
    return record


@router.get("/ops/overview")
def operations_overview() -> dict:
    """Links and runtime facts the operations console needs to render."""
    return {
        "environment": os.getenv("DEPLOY_ENVIRONMENT", "local"),
        "version": os.getenv("APP_VERSION", "dev"),
        "links": {
            "grafana": os.getenv("GRAFANA_PUBLIC_URL", "http://localhost:3001"),
            "prometheus": os.getenv("PROMETHEUS_PUBLIC_URL", "http://localhost:9090"),
            "jaeger": os.getenv("JAEGER_PUBLIC_URL", "http://localhost:16686"),
            "alertmanager": os.getenv("ALERTMANAGER_PUBLIC_URL", "http://localhost:9093"),
        },
        "ai": {"enabled": settings.enabled, "required": settings.required, "model": settings.model},
        "incident_state_backend": incident_state.backend,
        "telemetry": collector.status(),
    }
