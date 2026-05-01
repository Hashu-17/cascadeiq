from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from incident_state import incident_state
from telemetry.collector import collector
from telemetry.models import FailureDetection, ServiceHealth, TelemetryBatch, TelemetrySample
from telemetry.pipeline import detect_all, detect_and_open
from telemetry.store import telemetry_store

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


@router.get("/status")
def collector_status() -> dict:
    return {**collector.status(), "services": telemetry_store.services()}


@router.get("/services", response_model=list[ServiceHealth])
def service_health() -> list[ServiceHealth]:
    counts = incident_state.active_counts()
    services = sorted(set(telemetry_store.services()) | set(collector.config.targets))
    return [telemetry_store.health(name, counts.get(name, 0)) for name in services]


@router.get("/services/{service}/samples", response_model=list[TelemetrySample])
def service_samples(service: str) -> list[TelemetrySample]:
    samples = telemetry_store.window(service)
    if not samples and service not in collector.config.targets:
        raise HTTPException(status_code=404, detail="No telemetry for service")
    return samples


@router.post("/ingest", response_model=list[FailureDetection])
def ingest_samples(batch: TelemetryBatch, db: Session = Depends(get_db)) -> list[FailureDetection]:
    """Accept pushed telemetry and run failure detection for the touched services."""
    for sample in batch.samples:
        telemetry_store.add(sample)
    detections = []
    for service in sorted({s.service_name for s in batch.samples}):
        detection = detect_and_open(service, db=db)
        if detection is not None:
            detections.append(detection)
    return detections


@router.post("/evaluate", response_model=list[FailureDetection])
def evaluate(db: Session = Depends(get_db)) -> list[FailureDetection]:
    return detect_all(db=db)
