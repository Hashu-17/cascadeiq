from datetime import datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

from investigation.graph import run_investigation
from investigation.retrieval import RunbookIndex
from investigation.tools import IncidentContext, call_tool, tool_schemas
from simulations.generator import generate_incident_from_scenario


class ScriptedModel:
  """Stands in for ChatOllama: replays a fixed list of tool calls, records what it was sent."""
  model = "scripted"

  def __init__(self, steps):
    self.steps, self.seen = list(steps), []

  def bind_tools(self, tools):
    self.tools = tools
    return self

  def invoke(self, messages):
    self.seen.append(messages[-1])
    calls = self.steps.pop(0) if self.steps else []
    return AIMessage(
      content="",
      tool_calls=[{"name": n, "args": a, "id": f"call-{len(self.seen)}-{i}"} for i, (n, a) in enumerate(calls)],
      usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
    )


class NoEmbeddings:
  def embed_documents(self, texts):
    raise ConnectionError("no embedding model in tests")


def replay(name):
  inc = generate_incident_from_scenario(name)
  return {"service_name": inc["service_name"], "raw_logs": inc["raw_logs"], "telemetry": inc["incident_metadata"]["telemetry"]}


@pytest.fixture(scope="module")
def runbooks():
  return RunbookIndex(NoEmbeddings())


def test_runbook_retrieval_falls_back_to_tfidf_and_finds_the_right_runbook(runbooks):
  assert runbooks.mode == "tfidf"
  assert runbooks.search("disk io throughput no space left on device")[0]["runbook"] == "disk"
  assert runbooks.search("packet loss retransmits dropped requests")[0]["runbook"] == "loss"


def test_tool_schemas_are_valid_function_specs():
  names = {s["function"]["name"] for s in tool_schemas()}
  assert {"rank_suspects", "submit_diagnosis", "propose_action", "find_signatures"} <= names


def test_service_metrics_rank_root_service_first_on_its_fault(runbooks):
  ctx = IncidentContext("frontend", "", replay("replay-cpu")["telemetry"], runbooks)
  metrics = call_tool(ctx, "get_service_metrics", {"service": "checkoutservice"})
  assert metrics["metrics_after_alert_vs_before"]["cpu"]["rank_among_services"].startswith("1/")
  assert "error" in call_tool(ctx, "get_service_metrics", {"service": "nope"})
  assert "error" in call_tool(ctx, "not_a_tool", {})


def test_propose_action_only_records(runbooks):
  ctx = IncidentContext("frontend", "", None, runbooks)
  assert "error" in call_tool(ctx, "propose_action", {"action": "rm -rf", "target": "x", "reason": "y"})
  call_tool(ctx, "propose_action", {"action": "scale_out", "target": "checkoutservice", "reason": "cpu"})
  assert ctx.proposals == [{"action": "scale_out", "target": "checkoutservice", "reason": "cpu", "status": "PENDING_APPROVAL"}]


def test_agent_loop_runs_tools_and_submits(runbooks):
  model = ScriptedModel([
    [("rank_suspects", {})],
    [("get_service_metrics", {"service": "checkoutservice"})],
    [("search_runbooks", {"query": "cpu saturation mitigation"})],
    [("propose_action", {"action": "scale_out", "target": "checkoutservice", "reason": "CPU 18x baseline"}),
     ("submit_diagnosis", {"service": "checkoutservice", "fault": "cpu", "confidence": 0.9, "evidence": ["cpu ratio 2.9"]})],
  ])
  report = run_investigation(replay("replay-cpu"), model=model, runbooks=runbooks)
  assert report["completed"]
  assert report["diagnosis"]["service"] == "checkoutservice"
  assert [t["tool"] for t in report["trace"]] == ["rank_suspects", "get_service_metrics", "search_runbooks",
                                                   "propose_action", "submit_diagnosis"]
  assert report["trace"][0]["result"]["suspect_services"][0][0] == "checkoutservice"
  assert report["usage"]["input_tokens"] == 400
  assert model.seen[1].type == "tool"


def test_agent_gives_up_cleanly_when_model_never_calls_tools(runbooks):
  model = ScriptedModel([])
  report = run_investigation(replay("replay-cpu"), model=model, runbooks=runbooks)
  assert not report["completed"] and report["diagnosis"] is None and report["tool_calls"] == 0
  assert model.seen[-1].content.startswith("Continue using the tools")  # nudged once, then stopped


def test_agent_stops_at_the_step_limit(runbooks):
  model = ScriptedModel([[("search_logs", {"query": "error"})]] * 50)
  report = run_investigation(replay("replay-cpu"), model=model, runbooks=runbooks, max_steps=3)
  assert not report["completed"] and 0 < report["tool_calls"] <= 3


def test_agent_uses_signatures_and_changes_without_telemetry(runbooks):
  at = datetime(2026, 5, 31, 9, 0)
  incident = {
    "service_name": "gateway",
    "raw_logs": "[t] orders: TypeError: Cannot read properties of undefined (reading 'sku')\n[t] gateway: 502 from orders",
    "changes": [{"service": "orders", "kind": "deploy", "description": "orders v2.4.0", "created_at": at - timedelta(minutes=4)}],
    "at": at,
  }
  model = ScriptedModel([
    [("find_signatures", {}), ("recent_changes", {"service": "orders"})],
    [("search_logs", {"query": "TypeError", "service": "orders"})],
    [("submit_diagnosis", {"service": "orders", "fault": "unhandled_null", "confidence": 0.85,
                           "evidence": ["TypeError after orders v2.4.0 deploy"]})],
  ])
  report = run_investigation(incident, model=model, runbooks=runbooks)
  signatures, changes, logs = (t["result"] for t in report["trace"][:3])
  assert signatures["matches"][0]["id"] == "unhandled_null" and signatures["matches"][0]["service"] == "orders"
  assert changes["changes"][0]["description"] == "orders v2.4.0"
  assert logs["total_matches"] == 1
  assert report["diagnosis"]["fault"] == "unhandled_null"


def test_diagnosis_accepts_unknown_but_not_made_up_faults(runbooks):
  ctx = IncidentContext("gateway", "", None, runbooks)
  args = {"service": "orders", "confidence": 0.3, "evidence": ["no signal fits"]}
  assert "error" in call_tool(ctx, "submit_diagnosis", {**args, "fault": "gremlins"})
  assert call_tool(ctx, "submit_diagnosis", {**args, "fault": "unknown"}) == {"accepted": True}


def fake_report(service="payment-service"):
  return {"diagnosis": {"service": service, "fault": "unknown", "confidence": 0.4, "evidence": ["x"]},
          "completed": True, "tool_calls": 3, "wall_time_s": 1.5, "trace": [], "usage": {},
          "proposed_actions": [{"action": "restart_service", "target": service, "reason": "r", "status": "PENDING_APPROVAL"}]}


def test_worker_investigates_uncertain_incidents_and_skips_settled_ones(client):
  import worker

  uncertain = client.post("/api/simulate/api-failure").json()
  settled = client.post("/api/simulate/replay-cpu").json()
  seen = []

  def investigate(incident):
    seen.append(incident["service_name"])
    return fake_report()

  assert worker.handle(uncertain["incident_id"], investigate) == "AWAITING_APPROVAL"
  assert worker.handle(settled["incident_id"], investigate) == "SKIPPED"
  assert seen == ["payment-service"]
  body = client.get(f"/api/incident/{uncertain['incident_id']}").json()
  assert body["workflow_status"] == "AWAITING_APPROVAL"
  assert body["agent_report"]["diagnosis"]["service"] == "payment-service"


def test_worker_records_agent_failure(client):
  import worker

  incident = client.post("/api/simulate/api-failure").json()

  def broken(_incident):
    raise ConnectionError("ollama unreachable")

  assert worker.handle(incident["incident_id"], broken) == "AGENT_FAILED"


def test_human_approves_or_rejects_proposed_actions(client):
  import worker

  incident = client.post("/api/simulate/api-failure").json()
  worker.handle(incident["incident_id"], lambda _: fake_report())
  wf = incident["workflow_id"]
  assert client.post(f"/api/workflows/{wf}/actions/0", json={"decision": "maybe"}).status_code == 422
  assert client.post(f"/api/workflows/{wf}/actions/5", json={"decision": "approve"}).status_code == 404
  body = client.post(f"/api/workflows/{wf}/actions/0", json={"decision": "approve"}).json()
  assert body["agent_report"]["proposed_actions"][0]["status"] == "APPROVED"
  assert body["status"] == "TRIAGED"
  assert client.post(f"/api/workflows/{wf}/actions/0", json={"decision": "reject"}).status_code == 409
