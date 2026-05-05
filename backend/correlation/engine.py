"""Correlate incidents that are close in time and linked by dependencies."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from correlation.dependencies import DependencyGraph


@dataclass(frozen=True)
class IncidentRef:
    incident_id: str
    service_name: str
    incident_type: str
    severity: str
    timestamp: datetime
    probable_cause: str | None = None


@dataclass
class CorrelationCluster:
    correlation_id: str
    incidents: list[IncidentRef]
    root_service: str
    root_incident_id: str
    edges: list[dict] = field(default_factory=list)
    score: float = 0.0

    @property
    def services(self) -> list[str]:
        return sorted({i.service_name for i in self.incidents})

    def as_dict(self) -> dict:
        start = min(i.timestamp for i in self.incidents)
        end = max(i.timestamp for i in self.incidents)
        return {
            "correlation_id": self.correlation_id,
            "root_service": self.root_service,
            "root_incident_id": self.root_incident_id,
            "services": self.services,
            "impacted_services": [s for s in self.services if s != self.root_service],
            "incident_ids": [i.incident_id for i in self.incidents],
            "incidents": [
                {
                    "incident_id": i.incident_id,
                    "service_name": i.service_name,
                    "incident_type": i.incident_type,
                    "severity": i.severity,
                    "timestamp": i.timestamp.isoformat(),
                    "probable_cause": i.probable_cause,
                }
                for i in self.incidents
            ],
            "edges": self.edges,
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "span_seconds": int((end - start).total_seconds()),
            "score": self.score,
        }


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _find(parent: dict[str, str], key: str) -> str:
    while parent[key] != key:
        parent[key] = parent[parent[key]]
        key = parent[key]
    return key


def _select_root(members: list[IncidentRef], graph: DependencyGraph) -> IncidentRef:
    services = {m.service_name for m in members}
    # The root is a failing service none of whose dependencies are also failing.
    upstream = [s for s in services if not any(graph.depends_on(s, other) for other in services)]
    candidates = [m for m in members if m.service_name in upstream] or members
    return min(candidates, key=lambda m: _aware(m.timestamp))


def correlate(
    incidents: list[IncidentRef],
    graph: DependencyGraph,
    window_seconds: int = 600,
) -> list[CorrelationCluster]:
    """Group incidents into clusters; only multi-incident clusters are returned."""
    parent = {i.incident_id: i.incident_id for i in incidents}
    for index, first in enumerate(incidents):
        for second in incidents[index + 1:]:
            gap = abs((_aware(first.timestamp) - _aware(second.timestamp)).total_seconds())
            if gap <= window_seconds and graph.related(first.service_name, second.service_name):
                parent[_find(parent, first.incident_id)] = _find(parent, second.incident_id)

    groups: dict[str, list[IncidentRef]] = {}
    for incident in incidents:
        groups.setdefault(_find(parent, incident.incident_id), []).append(incident)

    clusters = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda m: _aware(m.timestamp))
        root = _select_root(members, graph)
        services = sorted({m.service_name for m in members})
        edges = [
            {"from": root.service_name, "to": service, "path": graph.path(service, root.service_name)}
            for service in services
            if service != root.service_name and graph.depends_on(service, root.service_name)
        ]
        cross_service = len(services) > 1
        span = (_aware(members[-1].timestamp) - _aware(members[0].timestamp)).total_seconds()
        proximity = max(0.0, 1 - span / max(window_seconds, 1))
        score = round(min(0.95, 0.45 + 0.25 * cross_service + 0.1 * len(edges) + 0.2 * proximity), 2)
        clusters.append(CorrelationCluster(
            correlation_id=f"corr-{root.incident_id[:8]}",
            incidents=members,
            root_service=root.service_name,
            root_incident_id=root.incident_id,
            edges=edges,
            score=score,
        ))
    return sorted(clusters, key=lambda c: _aware(c.incidents[0].timestamp), reverse=True)


def cluster_for(incident_id: str, clusters: list[CorrelationCluster]) -> CorrelationCluster | None:
    for cluster in clusters:
        if any(i.incident_id == incident_id for i in cluster.incidents):
            return cluster
    return None
