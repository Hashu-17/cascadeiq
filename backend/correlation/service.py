"""Load incidents from the database and correlate them."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from correlation.dependencies import DependencyGraph
from correlation.engine import CorrelationCluster, IncidentRef, cluster_for, correlate
from database import Incident, Workflow
from observability.prometheus import CORRELATION_CLUSTERS

WINDOW_SECONDS = int(os.getenv("CORRELATION_WINDOW_SECONDS", "600"))
LOOKBACK_MINUTES = int(os.getenv("CORRELATION_LOOKBACK_MINUTES", "120"))

dependency_graph = DependencyGraph.from_env()


def _as_aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def load_refs(db: Session, include_resolved: bool = False) -> list[IncidentRef]:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=LOOKBACK_MINUTES)
    query = db.query(Incident)
    if not include_resolved:
        query = query.filter(Incident.status == "ACTIVE")
    incidents = [i for i in query.all() if _as_aware(i.incident_timestamp or i.created_at) >= cutoff]
    causes = {
        w.incident_id: w.probable_cause
        for w in db.query(Workflow).filter(Workflow.incident_id.in_([i.incident_id for i in incidents])).all()
    } if incidents else {}
    return [
        IncidentRef(
            incident_id=i.incident_id,
            service_name=i.service_name,
            incident_type=i.incident_type or "UNKNOWN",
            severity=i.severity or "MEDIUM",
            timestamp=_as_aware(i.incident_timestamp or i.created_at),
            probable_cause=causes.get(i.incident_id),
        )
        for i in incidents
    ]


def correlate_incidents(db: Session, include_resolved: bool = False) -> list[CorrelationCluster]:
    clusters = correlate(load_refs(db, include_resolved), dependency_graph, WINDOW_SECONDS)
    if not include_resolved:
        CORRELATION_CLUSTERS.set(len(clusters))
    return clusters


def correlation_for_incident(db: Session, incident_id: str) -> CorrelationCluster | None:
    return cluster_for(incident_id, correlate_incidents(db, include_resolved=True))


def describe_correlation(cluster: CorrelationCluster | None, service: str) -> str:
    """Short text used as AI reasoning context."""
    if cluster is None:
        return "No correlated incidents on related services in the current window."
    others = [f"{i.service_name} {i.incident_type} at {i.timestamp.isoformat()}"
              for i in cluster.incidents if i.service_name != service]
    upstream = "this service" if cluster.root_service == service else cluster.root_service
    return (f"Correlated with {len(cluster.incidents) - 1} incident(s): {'; '.join(others) or 'same service'}. "
            f"Dependency analysis points to {upstream} as the most upstream failing service.")
