"""Fast triage before any LLM call, in order of how explicit the evidence is:

1. fault catalogue: a known signature in the logs or recent changes (expired cert, bad deploy, ...)
2. trained root-cause model on per-service telemetry: where the fault is, and what for resource faults
3. keyword rules when neither applies

Runs on every incident in milliseconds. A confident verdict on a known fault is final; anything
else (low confidence, an unknown fault, a symptom-only signature, no evidence) goes to the LLM.
"""
from __future__ import annotations

import logging

from ml.baseline import keyword_predict
from ml.train import CONFIDENCE_THRESHOLD
from orchestration.fault_catalogue import BY_ID, match_signatures

logger = logging.getLogger(__name__)

FAULT_ACTIONS = {
  "cpu": "Scale out or throttle the CPU-bound workload on {service}.",
  "mem": "Restart {service} and raise its memory limit; check for a leak.",
  "disk": "Free disk or move heavy I/O off {service}.",
  "delay": "Check the network path to {service} and fail over if latency persists.",
  "loss": "Check the network path to {service}; packet loss drops requests.",
  "socket": "Raise {service}'s file-descriptor limit and find the connection leak.",
  "code": "Roll back {service}'s latest deploy and read its new stack traces.",
}


SIGNATURE_ACTIONS = {
  "rollback_deploy": "Roll back the latest change on {service}.",
  "failover": "Fail over away from {service} or its dependency.",
  "throttle_process": "Throttle traffic into {service} and fix the hot path.",
  "scale_out": "Scale out {service} or raise its pool size.",
  "increase_resources": "Raise {service}'s resource limits.",
  "reschedule_pods": "Reschedule {service}'s pods onto healthy nodes.",
  "restart_service": "Restart {service}.",
}


def _from_signature(match: dict, pred: dict | None) -> dict:
  service = match["service"]
  summary = f"Signature {match['id']}: {match['evidence_lines']} matching log lines"
  if match["changes"]:
    summary += f", after {match['changes'][0]['kind']} '{match['changes'][0]['description']}'"
  summary += "."
  if pred:
    summary += f" Model suspects: {', '.join(s for s, _ in pred['suspect_services'])}."
  return {
    "source": "signature",
    "service": service,
    "fault": match["id"],
    "probable_cause": f"{match['description']} on {service}",
    "confidence": match["confidence"],
    "summary": summary,
    "recommendation": SIGNATURE_ACTIONS[match["suggested_action"]].format(service=service),
  }


def _model_prediction(telemetry: list[dict]) -> dict | None:
  from ml.predictor import predict_root_cause

  try:
    return predict_root_cause(telemetry)
  except Exception:  # noqa: BLE001
    logger.exception("Root-cause model failed")
    return None


def _from_model(pred: dict) -> dict:
  from ml.predictor import FAULT_DESCRIPTIONS

  service = pred["service"]
  suspects = ", ".join(f"{s} ({p:.0%})" for s, p in pred["suspect_services"])
  if pred["unknown"]:
    return {
      "source": "model",
      "service": service,
      "fault": "unknown",
      "probable_cause": f"Unknown fault on {service}",
      # An unknown fault must never pass the confidence gate.
      "confidence": min(pred["confidence"], 0.3),
      "summary": (f"{service} is the top suspect, but its signals look unlike every trained fault "
                  f"(closest: {FAULT_DESCRIPTIONS[pred['fault']]}). Suspects: {suspects}."),
      "recommendation": f"Investigate {service}: new stack traces, recent deploys and config changes.",
    }
  return {
    "source": "model",
    "service": service,
    "fault": pred["fault"],
    "probable_cause": f"{FAULT_DESCRIPTIONS[pred['fault']]} on {service}",
    "confidence": pred["confidence"],
    "summary": f"{FAULT_DESCRIPTIONS[pred['fault']]} on {service} ({pred['confidence']:.0%}). Suspects: {suspects}.",
    "recommendation": FAULT_ACTIONS[pred["fault"]].format(service=service),
  }


def triage(state: dict) -> dict:
  metadata = state.get("metadata") or {}
  telemetry = metadata.get("telemetry")
  pred = _model_prediction(telemetry) if telemetry else None
  signatures = match_signatures(state.get("raw_logs", ""), state["service_name"], state.get("changes"), state.get("at"))
  if signatures:
    verdict = _from_signature(signatures[0], pred)
  elif pred:
    verdict = _from_model(pred)
  else:
    label, confidence = keyword_predict(f"{state.get('incident_type', '')} {state.get('raw_logs', '')}")
    verdict = {
      "source": "keywords",
      "service": state["service_name"],
      "fault": label or "unknown",
      "probable_cause": f"{label} (keyword match) on {state['service_name']}" if label else "Unknown",
      "confidence": confidence,
      "summary": "No known signature and no per-service telemetry; keyword rules only.",
      "recommendation": f"Inspect {state['service_name']} logs and recent changes.",
    }
  # A cause signature (not a symptom like "503 from bank") or a model verdict on a known fault,
  # above the gate, may skip the LLM specialists.
  symptom = verdict["source"] == "signature" and BY_ID[verdict["fault"]].symptom
  verdict["confident"] = verdict["source"] in ("signature", "model") and verdict["fault"] != "unknown" \
    and not symptom and verdict["confidence"] >= CONFIDENCE_THRESHOLD
  verdict["model"] = pred
  verdict["signatures"] = signatures[:3]
  return verdict


def triage_context(verdict: dict) -> str:
  """One paragraph for the LLM prompts: what the fast path already found."""
  parts = []
  if verdict["signatures"]:
    parts.append("Known fault signatures: " + "; ".join(
      f"{m['id']} on {m['service']} ({m['evidence_lines']} lines, e.g. {m['evidence'][0] if m['evidence'] else 'change event'})"
      for m in verdict["signatures"]) + ".")
  pred = verdict["model"]
  if pred:
    parts.append(f"Trained root-cause model: suspects {pred['suspect_services']}, fault probabilities for the top "
                 f"suspect {pred['fault_probabilities']}, looks unlike training faults: {pred['unknown']}.")
  if not parts:
    return "No known signature and no per-service telemetry."
  return " ".join(parts) + f" Not confident enough to skip investigation (gate {CONFIDENCE_THRESHOLD}), so verify."


def model_hypothesis(verdict: dict) -> dict:
  return {
    "agent_name": {"model": "root-cause-model", "signature": "fault-catalogue"}.get(verdict["source"], "keyword-rules"),
    "probable_cause": verdict["probable_cause"],
    "confidence": verdict["confidence"],
    "evidence": [verdict["summary"]],
    "recommendation": verdict["recommendation"],
  }


def model_verdict(state: dict) -> dict:
  """Graph output for the fast path: the model's answer, no LLM call."""
  verdict = state["triage"]
  hypothesis = model_hypothesis(verdict)
  return {
    "generated_description": state.get("original_description") or "",
    "hypotheses": [hypothesis],
    "synthesis": {
      "leading_agent": hypothesis["agent_name"],
      "probable_cause": verdict["probable_cause"],
      "confidence": verdict["confidence"],
      "recommendation": verdict["recommendation"],
      "analysis_summary": f"Fast-path verdict above the confidence gate: {verdict['summary']}",
    },
    "provider": "fault-catalogue" if verdict["source"] == "signature" else "root-cause-model",
    "model": verdict["model"]["model"] if verdict["model"] else "signature-rules",
  }
