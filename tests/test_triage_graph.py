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


def test_incident_without_telemetry_never_takes_the_fast_path():
  verdict = triage(state_for("db-outage"))
  assert verdict["source"] == "keywords" and not verdict["confident"]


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


def test_heuristic_path_keeps_rule_agents_without_telemetry(client):
  incident = client.post("/api/simulate/db-outage").json()
  assert incident["analysis_details"]["route"] == "heuristic"
  assert incident["analysis_details"]["triage"]["source"] == "keywords"
  assert incident["rca"]["root_cause_service"] == "auth-service"
