from langgraph.graph import END, START, StateGraph

from ai.model import create_model
from ai.nodes import (
  deployment_analysis_node,
  description_node,
  log_analysis_node,
  model_verdict_node,
  synthesis_node,
  triage_node,
)
from ai.state import IncidentReasoningState
from observability.tracing import span


def _traced(name, node, model):
  def run(state):
    with span(f"ai.node.{name}", **{"incident.id": state.get("incident_id")}):
      return node(state, model)
  return run


def route_after_triage(state: IncidentReasoningState) -> str:
  return state["route"]


def build_reasoning_graph(model=None):
  """classify -> model verdict when the trained model is confident on a known fault,
  otherwise -> description -> log analysis -> deployment analysis -> synthesis."""
  model = model or create_model()
  graph = StateGraph(IncidentReasoningState)
  graph.add_node("classify", _traced("classify", triage_node, model))
  graph.add_node("model_verdict", _traced("model_verdict", model_verdict_node, model))
  graph.add_node("description", _traced("description", description_node, model))
  graph.add_node("log_analysis", _traced("log_analysis", log_analysis_node, model))
  graph.add_node("deployment_analysis", _traced("deployment_analysis", deployment_analysis_node, model))
  graph.add_node("synthesize", _traced("synthesize", synthesis_node, model))
  graph.add_edge(START, "classify")
  graph.add_conditional_edges("classify", route_after_triage, {"model": "model_verdict", "llm": "description"})
  graph.add_edge("model_verdict", END)
  graph.add_edge("description", "log_analysis")
  graph.add_edge("log_analysis", "deployment_analysis")
  graph.add_edge("deployment_analysis", "synthesize")
  graph.add_edge("synthesize", END)
  return graph.compile()


def run_reasoning_graph(state: IncidentReasoningState, model=None) -> IncidentReasoningState:
  return build_reasoning_graph(model).invoke(state)
