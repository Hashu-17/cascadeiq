from datetime import datetime, timedelta, timezone

from correlation.dependencies import DependencyGraph, parse_topology
from correlation.engine import IncidentRef, correlate
from rca.analyzer import build_rca

GRAPH = DependencyGraph(parse_topology("gateway:payment-service,payment-service:auth-service|redis,auth-service:postgres"))
NOW = datetime.now(timezone.utc)


def _ref(incident_id, service, offset=0, kind="API_ERROR_RATE"):
    return IncidentRef(incident_id, service, kind, "HIGH", NOW + timedelta(seconds=offset))


def test_dependency_paths_are_transitive():
    assert GRAPH.path("gateway", "postgres") == ["gateway", "payment-service", "auth-service", "postgres"]
    assert GRAPH.depends_on("payment-service", "auth-service")
    assert not GRAPH.depends_on("auth-service", "payment-service")
    assert GRAPH.dependents("auth-service") == {"payment-service", "gateway"}


def test_cascading_failure_is_attributed_to_upstream_dependency():
    clusters = correlate([_ref("pay-1", "payment-service", 5), _ref("auth-1", "auth-service", 0)], GRAPH)
    assert len(clusters) == 1
    cluster = clusters[0]
    assert cluster.root_service == "auth-service"
    assert cluster.root_incident_id == "auth-1"
    assert cluster.edges[0]["path"] == ["payment-service", "auth-service"]


def test_root_is_upstream_even_when_reported_later():
    clusters = correlate([_ref("auth-1", "auth-service", 30), _ref("pay-1", "payment-service", 0)], GRAPH)
    assert clusters[0].root_service == "auth-service"


def test_unrelated_or_distant_incidents_do_not_correlate():
    graph = DependencyGraph(parse_topology("a:b,c:d"))
    assert correlate([_ref("1", "a"), _ref("2", "c")], graph) == []
    assert correlate([_ref("1", "payment-service", 0), _ref("2", "auth-service", 3600)], GRAPH, 600) == []


def test_rca_marks_dependent_incident_as_cascading():
    cluster = correlate([_ref("auth-1", "auth-service", 0), _ref("pay-1", "payment-service", 5)], GRAPH)[0]
    rca = build_rca(
        incident_id="pay-1", service_name="payment-service", incident_type="API_ERROR_RATE",
        probable_cause="Downstream dependency failure", confidence=0.6,
        hypotheses=[{"agent_name": "log-agent", "evidence": ["matched keyword: dependency"],
                     "recommendation": "Check auth", "confidence": 0.8}],
        cluster=cluster, graph=GRAPH, root_cause_hint="auth-service outage",
    )
    assert rca["cascading"] is True
    assert rca["root_cause_service"] == "auth-service"
    assert "auth-service outage" in rca["root_cause"]
    assert rca["dependency_path"] == ["payment-service", "auth-service"]

    root_rca = build_rca(
        incident_id="auth-1", service_name="auth-service", incident_type="SERVICE_UNAVAILABLE",
        probable_cause="Service unreachable", confidence=0.86, hypotheses=[],
        cluster=cluster, graph=GRAPH,
    )
    assert root_rca["cascading"] is False
    assert root_rca["blast_radius"] == ["payment-service"]
