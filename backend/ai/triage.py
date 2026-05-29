"""Fast triage before any LLM call: the trained root-cause model, or keyword rules without telemetry.

Runs on every incident in milliseconds. A confident verdict on a known fault is final; anything
else (low confidence, an unknown fault, no telemetry) is routed to the LLM specialists.
"""
from __future__ import annotations

import logging

from ml.baseline import keyword_predict
from ml.train import CONFIDENCE_THRESHOLD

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
  if pred:
    verdict = _from_model(pred)
  else:
    label, confidence = keyword_predict(f"{state.get('incident_type', '')} {state.get('raw_logs', '')}")
    verdict = {
      "source": "keywords",
      "service": state["service_name"],
      "fault": label or "unknown",
      "probable_cause": f"{label} (keyword match) on {state['service_name']}" if label else "Unknown",
      "confidence": confidence,
      "summary": "No per-service telemetry attached; keyword rules only.",
      "recommendation": f"Inspect {state['service_name']} logs and recent changes.",
    }
  # Only a trained-model verdict on a known fault may skip the LLM specialists.
  verdict["confident"] = verdict["source"] == "model" and verdict["fault"] != "unknown" \
    and verdict["confidence"] >= CONFIDENCE_THRESHOLD
  verdict["model"] = pred
  return verdict


def triage_context(verdict: dict) -> str:
  """One paragraph for the LLM prompts: what the fast path already found."""
  if verdict["source"] != "model":
    return "No trained-model verdict (no per-service telemetry)."
  pred = verdict["model"]
  return (f"Trained root-cause model: {verdict['summary']} Confidence {verdict['confidence']:.2f} is below "
          f"the {CONFIDENCE_THRESHOLD} gate or the fault is unknown, so verify it. "
          f"Fault probabilities for the top suspect: {pred['fault_probabilities']}.")


def model_hypothesis(verdict: dict) -> dict:
  return {
    "agent_name": "root-cause-model" if verdict["source"] == "model" else "keyword-rules",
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
      "analysis_summary": f"Root-cause model verdict above the confidence gate: {verdict['summary']}",
    },
    "provider": "root-cause-model",
    "model": verdict["model"]["model"],
  }
