"""Turn telemetry windows into failure detections and incidents."""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from database import Incident, SessionLocal
from incident_state import incident_state
from observability.prometheus import FAILURE_DETECTIONS
from telemetry.detector import detection_logs, evaluate_window
from telemetry.models import FailureDetection
from telemetry.settings import telemetry_settings
from telemetry.store import TelemetryStore, telemetry_store

logger = logging.getLogger(__name__)


def _has_open_incident(db: Session, service: str, kind: str) -> bool:
    return db.query(Incident).filter(
        Incident.service_name == service,
        Incident.incident_type == kind,
        Incident.status == "ACTIVE",
    ).first() is not None


def detect_and_open(
    service: str,
    db: Session | None = None,
    store: TelemetryStore = telemetry_store,
    create_incidents: bool | None = None,
) -> FailureDetection | None:
    """Evaluate one service and open an incident for a new failure signal."""
    samples = store.window(service)
    detection = evaluate_window(service, samples)
    if detection is None:
        return None

    create = telemetry_settings.auto_create_incidents if create_incidents is None else create_incidents
    owns_session = db is None
    db = db or SessionLocal()
    try:
        if _has_open_incident(db, service, detection.kind):
            return detection
        if not incident_state.acquire_cooldown(service, detection.kind, telemetry_settings.cooldown_seconds):
            return detection

        FAILURE_DETECTIONS.labels(service=service, kind=detection.kind).inc()
        logger.warning("Failure detected: %s", detection.summary)
        if not create:
            return detection

        from orchestration.ingestion import ingest_incident

        incident, _ = ingest_incident(
            db,
            service_name=service,
            incident_type=detection.kind,
            severity=detection.severity,
            description=detection.summary,
            raw_logs=detection_logs(samples),
            timestamp=detection.detected_at,
            metadata={
                "source": "telemetry",
                "error_rate": detection.error_rate,
                "latency_p95_ms": detection.latency_p95_ms,
                "sample_count": detection.sample_count,
                "evidence": detection.evidence,
                "failing_trace_ids": detection.trace_ids,
            },
            source="telemetry",
        )
        detection.incident_id = incident.incident_id
        return detection
    finally:
        if owns_session:
            db.close()


def detect_all(db: Session | None = None, store: TelemetryStore = telemetry_store) -> list[FailureDetection]:
    detections = []
    for service in store.services():
        detection = detect_and_open(service, db=db, store=store)
        if detection is not None:
            detections.append(detection)
    return detections
