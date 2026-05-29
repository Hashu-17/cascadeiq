"""Root cause analysis combining agent reasoning with failure correlation."""
from __future__ import annotations

from datetime import datetime, timezone

from correlation.dependencies import DependencyGraph
from correlation.engine import CorrelationCluster


def _top_recommendation(hypotheses: list[dict] | None) -> str | None:
    ranked = sorted(hypotheses or [], key=lambda h: h.get("confidence") or 0, reverse=True)
    for hypothesis in ranked:
        if hypothesis.get("recommendation"):
            return hypothesis["recommendation"]
    return None


def build_rca(
    *,
    incident_id: str,
    service_name: str,
    incident_type: str,
    probable_cause: str | None,
    confidence: float | None,
    hypotheses: list[dict] | None,
    cluster: CorrelationCluster | None,
    graph: DependencyGraph,
    root_cause_hint: str | None = None,
    suspect_service: str | None = None,
) -> dict:
    evidence: list[str] = []
    for hypothesis in hypotheses or []:
        for item in (hypothesis.get("evidence") or [])[:2]:
            evidence.append(f"{hypothesis.get('agent_name', 'agent')}: {item}")

    root_service = service_name
    cascading = False
    blast_radius: list[str] = []
    dependency_path: list[str] | None = None
    local_cause = probable_cause or f"{incident_type} on {service_name}"
    root_cause = local_cause
    score = confidence if confidence is not None else 0.5

    if cluster is not None:
        root_service = cluster.root_service
        blast_radius = [s for s in cluster.services if s != root_service]
        timeline = ", ".join(f"{i.service_name}:{i.incident_type}" for i in cluster.incidents)
        evidence.append(f"correlated incidents ({cluster.correlation_id}): {timeline}")
        if root_service != service_name:
            cascading = True
            dependency_path = graph.path(service_name, root_service)
            upstream_cause = root_cause_hint or next(
                (i.probable_cause or i.incident_type for i in cluster.incidents
                 if i.incident_id == cluster.root_incident_id),
                "upstream failure",
            )
            root_cause = f"Cascading failure from {root_service}: {upstream_cause}"
            if dependency_path:
                evidence.append("dependency path: " + " -> ".join(dependency_path))
            score = max(score, cluster.score)
        else:
            score = min(0.99, max(score, 0.5) + 0.05 * len(blast_radius))

    elif suspect_service and suspect_service != service_name:
        # No correlated incidents, but the model localised the fault to another service
        # from per-service telemetry: the alerting service is showing a symptom.
        root_service = suspect_service
        cascading = True
        dependency_path = graph.path(service_name, root_service)
        root_cause = local_cause
        evidence.append(f"root-cause model localised {root_service} from per-service telemetry")

    if cascading:
        recommendation = (f"Stabilise {root_service} first; {service_name} depends on it and "
                          f"should recover once the upstream failure clears.")
    else:
        recommendation = _top_recommendation(hypotheses) or f"Investigate {service_name} directly."
        if blast_radius:
            recommendation += f" Downstream services affected: {', '.join(blast_radius)}."

    return {
        "incident_id": incident_id,
        "root_cause_service": root_service,
        "root_cause": root_cause,
        "local_cause": local_cause,
        "confidence": round(min(score, 0.99), 2),
        "cascading": cascading,
        "correlation_id": cluster.correlation_id if cluster else None,
        "blast_radius": blast_radius,
        "dependency_path": dependency_path,
        "evidence": evidence[:10],
        "recommendation": recommendation,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
    }
