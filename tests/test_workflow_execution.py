from database import Incident
from observability.trace_store import TraceStore
from orchestration.workflow_engine import process_workflow_incident


def test_process_workflow_incident_runs_agents_and_records_traces(db_session):
    incident = Incident(
        incident_id="inc-test-100",
        service_name="payment-service",
        severity="HIGH",
        incident_type="API_TIMEOUT",
        description="Redis connection timeout in payment processor",
        raw_logs="Redis connection timeout after 3000ms while authenticating token",
        incident_metadata={"version": "v2.4.1", "recent_deployment": True},
        status="ACTIVE",
    )
    db_session.add(incident)
    db_session.commit()

    workflow = process_workflow_incident(incident, db_session)

    assert workflow.status == "TRIAGED"
    assert workflow.ai_provider == "heuristic"
    assert "Redis" in workflow.probable_cause
    assert workflow.confidence > 0.70
    agent_names = [h["agent_name"] for h in workflow.hypotheses]
    assert "log-agent" in agent_names
    assert "deployment-agent" in agent_names

    assert workflow.rca["root_cause_service"] == "payment-service"
    assert workflow.rca["cascading"] is False

    stages = [t.stage for t in TraceStore(db_session).list_for_workflow(workflow.workflow_id)]
    for stage in ("ingestion", "correlation", "graph_start", "graph_completion", "root_cause"):
        assert stage in stages


def test_ai_failure_falls_back_to_heuristics(db_session, monkeypatch):
    from ai.settings import AISettings
    import orchestration.workflow_engine as engine

    monkeypatch.setattr(engine, "settings", AISettings(enabled=True, required=False))

    def broken_graph(_state):
        raise ConnectionError("ollama unreachable")

    monkeypatch.setattr(engine, "run_reasoning_graph", broken_graph)
    incident = Incident(incident_id="inc-ai-down", service_name="auth-service", severity="HIGH",
                        incident_type="DB_CONNECTION_FAILURE", raw_logs="database pool exhausted",
                        incident_metadata={}, status="ACTIVE")
    db_session.add(incident)
    db_session.commit()

    workflow = process_workflow_incident(incident, db_session)

    assert workflow.status == "TRIAGED"
    # "pool exhausted" is a known catalogue signature, so the fallback answers without the rule agents.
    assert workflow.ai_provider == "fault-catalogue"
    stages = [t.stage for t in TraceStore(db_session).list_for_workflow(workflow.workflow_id)]
    assert "graph_failure" in stages


def test_required_ai_failure_marks_workflow_failed(db_session, monkeypatch):
    from ai.settings import AISettings
    import orchestration.workflow_engine as engine

    monkeypatch.setattr(engine, "settings", AISettings(enabled=True, required=True))
    monkeypatch.setattr(engine, "run_reasoning_graph", lambda _s: (_ for _ in ()).throw(TimeoutError("slow")))
    incident = Incident(incident_id="inc-ai-required", service_name="auth-service", severity="HIGH",
                        incident_type="API_TIMEOUT", raw_logs="timeout", incident_metadata={}, status="ACTIVE")
    db_session.add(incident)
    db_session.commit()

    workflow = process_workflow_incident(incident, db_session)

    assert workflow.status == "AI_ANALYSIS_FAILED"
    assert "TimeoutError" in workflow.ai_error
