from ai.contracts import AIHypothesis, AISynthesis, IncidentDescription
from ai.graph import run_reasoning_graph
from ai.triage import triage
from simulations.generator import generate_incident_from_scenario


class FakeLLM:
  """Stands in for ChatOllama: answers every structured-output call, records the prompts."""

  def __init__(self):
    self.prompts = []

  def with_structured_output(self, schema):
    llm = self

    class Bound:
      def invoke(self, prompt):
        llm.prompts.append(prompt)
        if schema is IncidentDescription:
          return IncidentDescription(description="Checkout is slow")
        if schema is AIHypothesis:
          return AIHypothesis(agent_name="x", probable_cause="CPU saturation on checkoutservice",
                              confidence=0.7, recommendation="Scale checkoutservice.")
        return AISynthesis(leading_agent="log-agent", probable_cause="CPU saturation on checkoutservice",
                           confidence=0.7, recommendation="Scale checkoutservice.", analysis_summary="ok")

    return Bound()


def state_for(scenario):
  inc = generate_incident_from_scenario(scenario)
  return {
    "incident_id": "i-1",
    "service_name": inc["service_name"],
    "incident_type": inc["incident_type"],
    "severity": inc["severity"],
    "original_description": inc["description"],
    "raw_logs": inc["raw_logs"],
    "metadata": inc["incident_metadata"],
    "correlation": "none",
  }


def test_confident_model_verdict_skips_the_llm():
  llm = FakeLLM()
  result = run_reasoning_graph(state_for("replay-cpu"), model=llm)
  assert result["route"] == "model"
  assert llm.prompts == []
  assert result["synthesis"]["probable_cause"] == "CPU saturation on checkoutservice"
  assert result["hypotheses"][0]["agent_name"] == "root-cause-model"


def test_low_confidence_goes_to_llm_specialists_with_model_context(monkeypatch):
  import ai.triage
  monkeypatch.setattr(ai.triage, "CONFIDENCE_THRESHOLD", 0.999)
  llm = FakeLLM()
  result = run_reasoning_graph(state_for("replay-cpu"), model=llm)
  assert result["route"] == "llm"
  assert len(llm.prompts) == 4  # description, log, deployment, synthesis
  assert "Trained root-cause model" in llm.prompts[1] and "Trained root-cause model" in llm.prompts[-1]
  agents = [h["agent_name"] for h in result["hypotheses"]]
  assert agents == ["root-cause-model", "log-agent", "deployment-agent"]


def test_incident_without_telemetry_or_signature_never_takes_the_fast_path():
  verdict = triage(state_for("api-failure"))
  assert verdict["source"] == "keywords" and not verdict["confident"]


def test_known_signature_is_final_and_names_its_service():
  verdict = triage(state_for("db-outage"))
  assert (verdict["source"], verdict["fault"], verdict["service"]) == ("signature", "connection_pool_exhausted", "auth-service")
  assert verdict["confident"]


def test_symptom_signature_alone_goes_to_investigation():
  state = {**state_for("api-failure"), "raw_logs": "[t] bank: maintenance mode\n[t] payment: call to bank failed: 503 from bank"}
  verdict = triage(state)
  assert (verdict["fault"], verdict["service"]) == ("dependency_down", "bank") and not verdict["confident"]


def test_unknown_fault_is_routed_not_labelled(monkeypatch):
  import ml.predictor
  real = ml.predictor.predict_root_cause
  monkeypatch.setattr(ml.predictor, "predict_root_cause",
                      lambda telemetry, bundle=None: {**real(telemetry, bundle), "unknown": True})
  verdict = triage(state_for("replay-cpu"))
  assert verdict["fault"] == "unknown" and verdict["confidence"] <= 0.3 and not verdict["confident"]
  assert verdict["probable_cause"] == "Unknown fault on checkoutservice"


def test_replay_through_the_api_localises_the_culprit_behind_the_alert(client):
  incident = client.post("/api/simulate/replay-disk").json()
  assert incident["service_name"] == "frontend"
  assert incident["probable_cause"] == "Disk I/O saturation on checkoutservice"
  assert incident["analysis_details"]["route"] == "model"
  assert incident["rca"]["root_cause_service"] == "checkoutservice"
  assert incident["rca"]["cascading"] is True


def test_heuristic_path_keeps_rule_agents_without_evidence(client):
  incident = client.post("/api/simulate/api-failure").json()
  assert incident["analysis_details"]["route"] == "heuristic"
  assert incident["analysis_details"]["triage"]["source"] == "keywords"
  assert incident["rca"]["root_cause_service"] == "payment-service"


def test_change_event_turns_errors_into_a_bad_deploy_verdict(client):
  from datetime import datetime, timedelta, timezone
  now = datetime.now(timezone.utc)
  change = {"service_name": "orders", "kind": "deploy", "description": "orders v2.3.1",
            "created_at": (now - timedelta(minutes=3)).isoformat()}
  assert client.post("/api/changes", json=change).status_code == 200
  assert client.post("/api/changes", json={**change, "kind": "reboot"}).status_code == 422
  assert client.get("/api/changes", params={"service": "orders"}).json()[0]["description"] == "orders v2.3.1"

  incident = client.post("/api/incident", json={
    "service_name": "gateway", "incident_type": "ERROR_RATE", "severity": "HIGH",
    "raw_logs": "[t] orders: ERROR handling request /checkout\n[t] orders: ERROR handling request /checkout",
    "timestamp": now.isoformat(),
  }).json()
  triage_ = incident["analysis_details"]["triage"]
  assert (triage_["fault"], triage_["service"]) == ("bad_deploy", "orders")
  assert triage_["signatures"][0]["changes"][0]["description"] == "orders v2.3.1"
  assert incident["rca"]["root_cause_service"] == "orders"
