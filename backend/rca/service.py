from __future__ import annotations

from sqlalchemy.orm import Session

from correlation.engine import CorrelationCluster
from correlation.service import correlation_for_incident, dependency_graph
from database import Incident, Workflow
from rca.analyzer import build_rca


def compute_rca(
    db: Session,
    incident: Incident,
    workflow: Workflow | None,
    cluster: CorrelationCluster | None = None,
    use_cluster: bool = False,
) -> dict:
    if not use_cluster:
        cluster = correlation_for_incident(db, incident.incident_id)
    root_hint = None
    if cluster is not None and cluster.root_incident_id != incident.incident_id:
        root_workflow = db.query(Workflow).filter(Workflow.incident_id == cluster.root_incident_id).first()
        root_hint = root_workflow.probable_cause if root_workflow else None
    return build_rca(
        incident_id=incident.incident_id,
        service_name=incident.service_name,
        incident_type=incident.incident_type or "UNKNOWN",
        probable_cause=workflow.probable_cause if workflow else None,
        confidence=workflow.confidence if workflow else None,
        hypotheses=workflow.hypotheses if workflow else [],
        cluster=cluster,
        graph=dependency_graph,
        root_cause_hint=root_hint,
        suspect_service=_model_suspect(workflow),
    )


def _model_suspect(workflow: Workflow | None) -> str | None:
    """The service the root-cause model or a fault signature pointed at, if any."""
    verdict = ((workflow.analysis_details or {}) if workflow else {}).get("triage") or {}
    return verdict.get("service") if verdict.get("source") in ("model", "signature") else None
