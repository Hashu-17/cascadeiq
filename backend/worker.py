"""Consumes incident_queue and runs the investigation agent on incidents the fast path couldn't settle.

    cd backend && python worker.py

The API answers every incident in the request (fast path or LLM specialists). The agent is
slower, minutes on a local model, so it runs here, after the workflow is stored.
"""
import json
import logging
import os
import time

from api.routes.changes import naive_utc, recent_changes
from database import Incident, SessionLocal, Workflow, ensure_schema
from incident_queue import INCIDENT_QUEUE
from observability.trace_store import TraceStore
from redis_client import get_redis_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("worker")

ALWAYS_INVESTIGATE = {"CRITICAL"}
WAIT_FOR_WORKFLOW_SECONDS = float(os.getenv("WORKER_WAIT_FOR_WORKFLOW_SECONDS", "30"))
ANALYSIS_PENDING = {"INITIALIZED", "AI_ANALYSIS_RUNNING"}


def should_investigate(incident: Incident, workflow: Workflow) -> bool:
  """Skip incidents the classify node settled with a confident verdict, unless they're critical."""
  route = (workflow.analysis_details or {}).get("route")
  return route != "model" or (incident.severity or "").upper() in ALWAYS_INVESTIGATE


def _load(db, incident_id: str) -> tuple[Incident | None, Workflow | None]:
  """The queue message can arrive before the API has stored the workflow; wait briefly."""
  deadline = time.time() + WAIT_FOR_WORKFLOW_SECONDS
  while True:
    incident = db.query(Incident).filter(Incident.incident_id == incident_id).first()
    workflow = db.query(Workflow).filter(Workflow.incident_id == incident_id).first()
    if (workflow and workflow.status not in ANALYSIS_PENDING) or time.time() > deadline:
      return incident, workflow
    db.rollback()
    time.sleep(1)


def handle(incident_id: str, run_investigation) -> str:
  db = SessionLocal()
  try:
    incident, workflow = _load(db, incident_id)
    if not incident or not workflow:
      logger.warning("Incident %s or its workflow not found", incident_id)
      return "MISSING"
    if not should_investigate(incident, workflow):
      return "SKIPPED"

    traces = TraceStore(db)
    workflow.status = "AGENT_INVESTIGATING"
    traces.record(workflow_id=workflow.workflow_id, stage="investigation", status="in_progress",
                  message="Investigation agent started")
    db.commit()
    try:
      at = naive_utc(incident.incident_timestamp or incident.created_at)
      report = run_investigation({
        "service_name": incident.service_name,
        "raw_logs": incident.raw_logs,
        "telemetry": (incident.incident_metadata or {}).get("telemetry"),
        "changes": recent_changes(db, at),
        "at": at,
      })
      workflow.agent_report = report
      workflow.status = "AWAITING_APPROVAL" if report["proposed_actions"] else "TRIAGED"
      diagnosis = report["diagnosis"] or {}
      traces.record(
        workflow_id=workflow.workflow_id, stage="investigation", status="completed",
        message=(f"Agent diagnosis: {diagnosis.get('fault')} on {diagnosis.get('service')} "
                 f"after {report['tool_calls']} tool calls" if diagnosis else
                 f"Agent stopped without a diagnosis after {report['tool_calls']} tool calls"),
        duration_ms=int(report["wall_time_s"] * 1000),
      )
    except Exception as exc:  # noqa: BLE001
      logger.exception("Investigation failed for %s", incident_id)
      workflow.agent_report = {"error": str(exc)}
      workflow.status = "AGENT_FAILED"
      traces.record(workflow_id=workflow.workflow_id, stage="investigation", status="failed", message=str(exc))
    db.commit()
    return workflow.status
  finally:
    db.close()


def main() -> None:
  from investigation.graph import run_investigation

  ensure_schema()
  client = get_redis_client()
  logger.info("Worker listening on %s", INCIDENT_QUEUE)
  while True:
    try:
      item = client.brpop(INCIDENT_QUEUE, timeout=5)
    except Exception:  # noqa: BLE001
      logger.exception("Redis unavailable, retrying")
      time.sleep(5)
      continue
    if item:
      incident_id = json.loads(item[1])["incident_id"]
      logger.info("Incident %s -> %s", incident_id, handle(incident_id, run_investigation))


if __name__ == "__main__":
  main()
