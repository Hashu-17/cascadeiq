"""Single entry point for every incident source (API, simulation, telemetry)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from database import Incident, Workflow
from incident_queue import enqueue_incident
from incident_state import incident_state
from observability.prometheus import ACTIVE_INCIDENTS, INCIDENTS_CREATED
from observability.tracing import current_trace_id, span
from orchestration.workflow_engine import process_workflow_incident


def ingest_incident(
    db: Session,
    *,
    service_name: str,
    incident_type: str,
    severity: str = "MEDIUM",
    description: str | None = None,
    raw_logs: str = "",
    timestamp: datetime | None = None,
    metadata: dict | None = None,
    source: str = "api",
) -> tuple[Incident, Workflow]:
    incident_timestamp = timestamp or datetime.now(timezone.utc)
    description = description or f"Operational incident on {service_name}"
    metadata = dict(metadata or {})
    metadata.setdefault("source", source)

    with span("incident.ingest", **{
        "incident.service": service_name,
        "incident.type": incident_type,
        "incident.severity": severity,
        "incident.source": source,
    }) as current:
        metadata.setdefault("trace_id", current_trace_id())
        incident = Incident(
            incident_id=str(uuid.uuid4()),
            service_name=service_name,
            severity=(severity or "MEDIUM").upper(),
            incident_type=incident_type,
            original_description=description,
            description=description,
            raw_logs=raw_logs,
            incident_timestamp=incident_timestamp,
            incident_metadata=metadata,
            status="ACTIVE",
        )
        db.add(incident)
        db.commit()
        db.refresh(incident)
        current.set_attribute("incident.id", incident.incident_id)

        INCIDENTS_CREATED.labels(service=service_name, severity=incident.severity, source=source).inc()
        enqueue_incident(json.dumps({
            "incident_id": incident.incident_id,
            "service_name": service_name,
            "incident_type": incident_type,
            "source": source,
            "timestamp": incident_timestamp.isoformat(),
        }))
        incident_state.upsert(incident)
        refresh_active_gauge()

        workflow = process_workflow_incident(incident, db)
        incident_state.upsert(incident, workflow)
        return incident, workflow


def update_incident_status(db: Session, incident: Incident, status: str) -> Incident:
    incident.status = status.upper()
    db.commit()
    db.refresh(incident)
    incident_state.set_status(incident.incident_id, incident.service_name, incident.status)
    refresh_active_gauge()
    return incident


def refresh_active_gauge() -> None:
    counts = incident_state.active_counts()
    ACTIVE_INCIDENTS.clear()
    for service, count in counts.items():
        ACTIVE_INCIDENTS.labels(service=service).set(count)
