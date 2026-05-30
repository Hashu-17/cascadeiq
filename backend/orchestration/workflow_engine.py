from __future__ import annotations

import logging
import time

from sqlalchemy.orm import Session

from ai.errors import format_ai_error
from ai.graph import run_reasoning_graph
from ai.settings import settings
from api.routes.changes import naive_utc, recent_changes
from correlation.service import correlation_for_incident, describe_correlation
from database import Incident, Workflow
from observability.prometheus import WORKFLOW_DURATION, WORKFLOWS_COMPLETED
from observability.trace_store import TraceStore
from observability.tracing import span
from orchestration.heuristics import run_heuristic_analysis
from orchestration.state_manager import WorkflowStateManager
from rca.service import compute_rca

logger = logging.getLogger(__name__)


def _elapsed_ms(started: float) -> int:
  return int((time.perf_counter() - started) * 1000)


def _analyse(state: dict, trace_store: TraceStore, workflow_id: str) -> dict:
  """Run the LangGraph reasoning graph, falling back to heuristic agents."""
  if settings.enabled:
    try:
      with span("ai.reasoning_graph", **{"ai.model": settings.model}):
        return run_reasoning_graph(state)
    except Exception as exc:  # noqa: BLE001
      if settings.required:
        raise
      trace_store.record(
        workflow_id=workflow_id,
        stage="graph_failure",
        message=f"{format_ai_error(exc)}; continuing with heuristic agents",
        status="failed",
      )
      logger.warning("AI reasoning unavailable, using heuristics: %s", exc)
  with span("heuristic.analysis"):
    return run_heuristic_analysis(state)


def process_workflow_incident(incident: Incident, db: Session) -> Workflow:
  state_manager = WorkflowStateManager(db)
  trace_store = TraceStore(db)
  workflow = state_manager.create_workflow(incident.incident_id)
  with span("workflow.process", **{
    "workflow.id": workflow.workflow_id,
    "incident.id": incident.incident_id,
    "incident.service": incident.service_name,
  }) as current:
    trace_store.record(
      workflow_id=workflow.workflow_id,
      stage="ingestion",
      message=f"Incident '{incident.incident_id}' entered AI reasoning workflow",
      status="completed",
    )

    cluster = correlation_for_incident(db, incident.incident_id)
    correlation_context = describe_correlation(cluster, incident.service_name)
    trace_store.record(
      workflow_id=workflow.workflow_id,
      stage="correlation",
      message=correlation_context,
      status="completed",
    )

    state_manager.update_status(workflow, "AI_ANALYSIS_RUNNING")
    provider_label = settings.model if settings.enabled else "heuristic agents"
    trace_store.record(
      workflow_id=workflow.workflow_id,
      stage="graph_start",
      message=f"Starting incident reasoning with {provider_label}",
      status="in_progress",
    )

    started = time.perf_counter()
    at = naive_utc(incident.incident_timestamp or incident.created_at)
    state = {
      "incident_id": incident.incident_id,
      "service_name": incident.service_name,
      "incident_type": incident.incident_type,
      "severity": incident.severity or "MEDIUM",
      "original_description": incident.description or "",
      "raw_logs": incident.raw_logs or "",
      "metadata": incident.incident_metadata or {},
      "correlation": correlation_context,
      "changes": recent_changes(db, at),
      "at": at,
      "provider": "ollama",
      "model": settings.model,
    }
    try:
      result = _analyse(state, trace_store, workflow.workflow_id)
    except Exception as exc:  # noqa: BLE001
      message = format_ai_error(exc)
      state_manager.update_status(workflow, "AI_ANALYSIS_FAILED")
      workflow.ai_error = message
      trace_store.record(
        workflow_id=workflow.workflow_id,
        stage="graph_failure",
        message=message,
        status="failed",
        duration_ms=_elapsed_ms(started),
      )
      WORKFLOWS_COMPLETED.labels(status="AI_ANALYSIS_FAILED", provider="ollama").inc()
      current.set_attribute("workflow.status", "AI_ANALYSIS_FAILED")
      db.commit()
      db.refresh(workflow)
      return workflow

    synthesis = result["synthesis"]
    provider = result.get("provider", "ollama")
    if result.get("generated_description"):
      incident.description = result["generated_description"]
    workflow.probable_cause = synthesis["probable_cause"]
    workflow.confidence = synthesis["confidence"]
    workflow.analysis_severity = incident.severity or "MEDIUM"
    workflow.analysis_summary = (
      f"Multi-agent reasoning complete. Leading hypothesis: "
      f"'{synthesis['probable_cause']}' ({int(synthesis['confidence'] * 100)}% confidence). "
      f"Recommendation: {synthesis['recommendation']}"
    )
    workflow.hypotheses = result.get("hypotheses", [])
    workflow.ai_provider = provider
    workflow.ai_model = result.get("model", settings.model)
    workflow.ai_error = None
    verdict = result.get("triage")
    if verdict:
      route = result.get("route", "llm")
      workflow.analysis_details = {"triage": verdict, "route": route}
      trace_store.record(
        workflow_id=workflow.workflow_id,
        stage="triage",
        message=(f"{verdict['source']}: {verdict['probable_cause']} ({verdict['confidence']:.0%}); "
                 f"{'final, LLM skipped' if route == 'model' else 'routed to ' + route + ' analysis'}"),
        status="completed",
      )
    trace_store.record(
      workflow_id=workflow.workflow_id,
      stage="graph_completion",
      message=f"{provider} synthesis completed in {_elapsed_ms(started)}ms",
      status="completed",
      duration_ms=_elapsed_ms(started),
    )

    workflow.rca = compute_rca(db, incident, workflow, cluster=cluster, use_cluster=True)
    trace_store.record(
      workflow_id=workflow.workflow_id,
      stage="root_cause",
      message=(f"Root cause service {workflow.rca['root_cause_service']}: {workflow.rca['root_cause']}"),
      status="completed",
    )
    state_manager.update_status(workflow, "TRIAGED")
    WORKFLOWS_COMPLETED.labels(status="TRIAGED", provider=provider).inc()
    WORKFLOW_DURATION.labels(provider=provider).observe(time.perf_counter() - started)
    current.set_attribute("workflow.status", "TRIAGED")
    current.set_attribute("rca.root_service", workflow.rca["root_cause_service"])
    db.commit()
    db.refresh(workflow)
    return workflow
