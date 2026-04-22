from langgraph.graph import END, START, StateGraph

from ai.model import create_model
from ai.nodes import (
  deployment_analysis_node,
  description_node,
  log_analysis_node,
  synthesis_node,
)
from ai.state import IncidentReasoningState
from observability.tracing import span


def _traced(name, node, model):
  def run(state):
    with span(f"ai.node.{name}", **{"incident.id": state.get("incident_id")}):
      return node(state, model)
  return run


def build_reasoning_graph():
  model = create_model()
  graph = StateGraph(IncidentReasoningState)
  graph.add_node("description", _traced("description", description_node, model))
  graph.add_node("log_analysis", _traced("log_analysis", log_analysis_node, model))
  graph.add_node("deployment_analysis", _traced("deployment_analysis", deployment_analysis_node, model))
  graph.add_node("synthesize", _traced("synthesize", synthesis_node, model))
  graph.add_edge(START, "description")
  graph.add_edge("description", "log_analysis")
  graph.add_edge("log_analysis", "deployment_analysis")
  graph.add_edge("deployment_analysis", "synthesize")
  graph.add_edge("synthesize", END)
  return graph.compile()


def run_reasoning_graph(state: IncidentReasoningState) -> IncidentReasoningState:
  return build_reasoning_graph().invoke(state)
