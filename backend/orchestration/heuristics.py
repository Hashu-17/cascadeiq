"""Deterministic analysis used when the LLM reasoning graph is unavailable."""
from __future__ import annotations

import agents  # noqa: F401  registers the built-in agents
from agents.contracts import AgentInput
from agents.runner import run_all_agents
from ai.triage import model_hypothesis, model_verdict, triage


def run_heuristic_analysis(state: dict) -> dict:
    """Same routing as the reasoning graph: a confident model verdict is final,
    otherwise the rule-based agents run alongside the model's hypothesis."""
    verdict = triage(state)
    if verdict["confident"]:
        return {**model_verdict({**state, "triage": verdict}), "triage": verdict, "route": "model"}
    payload = AgentInput(
        incident_id=state["incident_id"],
        service_name=state["service_name"],
        incident_type=state["incident_type"],
        raw_logs=state.get("raw_logs", ""),
        metadata=state.get("metadata", {}),
    )
    result = run_all_agents(payload)
    hypotheses = [h.model_dump(mode="json") for h in result.hypotheses]
    if verdict["source"] != "keywords":
        hypotheses.append(model_hypothesis(verdict))
    if not hypotheses:
        raise RuntimeError("no heuristic agent produced a hypothesis")
    leading = max(hypotheses, key=lambda h: h["confidence"])
    return {
        "generated_description": state.get("original_description") or "",
        "hypotheses": hypotheses,
        "synthesis": {
            "leading_agent": leading["agent_name"],
            "probable_cause": leading["probable_cause"],
            "confidence": leading["confidence"],
            "recommendation": leading.get("recommendation") or "Inspect the affected service.",
            "analysis_summary": f"Heuristic agents selected {leading['agent_name']}.",
        },
        "provider": "heuristic",
        "model": "rule-based-agents",
        "triage": verdict,
        "route": "heuristic",
        "failed_agents": result.failed_agents,
    }
