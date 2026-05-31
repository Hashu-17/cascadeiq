"""Investigation agent: a LangGraph tool loop for incidents the fast path couldn't settle.

    START -> agent --tool calls--> tools --diagnosis submitted--> END
               ^                     |
               +---------------------+
    agent --no tool calls--> nudge (once) -> agent, then END

The LLM picks tools (classifier ranking, per-service metrics, log search, catalogue,
change events, runbooks), proposes remediations that only a human can approve, and ends
by submitting a diagnosis. Runs in the worker, not the request path: it takes minutes.
"""
from __future__ import annotations

import json
import time
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from ai.settings import settings
from investigation.retrieval import RunbookIndex
from investigation.tools import IncidentContext, call_tool, tool_schemas
from observability.tracing import span

MAX_STEPS = 10

SYSTEM_PROMPT = """You are an on-call SRE triaging a production incident in a microservice system.
The alert fired on the service named in the incident, but the root cause is often a different service.

Faults come in two kinds:
- Resource faults the classifier knows: cpu, mem, disk, delay (network latency), loss (packet loss),
  socket (socket exhaustion), and code (a bug in the service's code).
- Faults with explicit evidence: expired certificates, DNS failures, pool exhaustion, bad deploys or config,
  schema errors, rate limits and more. find_signatures checks for these.

How to work:
1. Call find_signatures and recent_changes. A matching signature or a change just before the alert is strong evidence.
2. Call rank_suspects to get the classifier's top suspects (when telemetry is attached).
3. Check the top suspect's own metrics with get_service_metrics. If its anomaly could be explained by
   another suspect, check that service too. Use compare_services to see whether an anomaly is local or spread.
4. Read the suspect's log lines and stack traces with search_logs. The top frame in the service's own code
   usually names the bug.
5. Use search_runbooks to confirm which fault the signals match and how to mitigate it.
6. Optionally propose at most 2 remediations with propose_action. They are only recorded for a human to approve.
7. Finish by calling submit_diagnosis exactly once with the service, the fault (a classifier label, a signature
   id, or "unknown" if nothing fits), a confidence between 0 and 1, and short evidence statements that cite
   values or log lines you saw.

If the evidence does not fit any fault, say "unknown" rather than forcing a label.
Keep each step short. Base claims only on tool results."""

NUDGE = "Continue using the tools, and finish with submit_diagnosis."


class InvestigationState(TypedDict, total=False):
  messages: Annotated[list, add_messages]
  nudged: bool


def create_tool_model():
  from langchain_ollama import ChatOllama

  return ChatOllama(model=settings.model, base_url=settings.ollama_base_url, temperature=0, num_ctx=8192)


@lru_cache(maxsize=1)
def default_runbooks() -> RunbookIndex:
  from langchain_ollama import OllamaEmbeddings

  return RunbookIndex(OllamaEmbeddings(model=settings.embedding_model, base_url=settings.ollama_base_url))


def build_investigation_graph(model, ctx: IncidentContext, trace: list):
  bound = model.bind_tools(tool_schemas())

  def agent(state: InvestigationState) -> dict:
    with span("investigation.agent"):
      return {"messages": [bound.invoke(state["messages"])]}

  def tools(state: InvestigationState) -> dict:
    replies = []
    for call in state["messages"][-1].tool_calls:
      with span(f"investigation.tool.{call['name']}"):
        result = call_tool(ctx, call["name"], call.get("args") or {})
      trace.append({"tool": call["name"], "args": call.get("args") or {}, "result": result})
      replies.append(ToolMessage(json.dumps(result, default=str)[:4000], tool_call_id=call.get("id") or call["name"],
                                 name=call["name"]))
    return {"messages": replies}

  def nudge(state: InvestigationState) -> dict:
    return {"messages": [HumanMessage(NUDGE)], "nudged": True}

  def after_agent(state: InvestigationState) -> str:
    if state["messages"][-1].tool_calls:
      return "tools"
    return END if state.get("nudged") else "nudge"

  def after_tools(state: InvestigationState) -> str:
    return END if ctx.diagnosis else "agent"

  graph = StateGraph(InvestigationState)
  graph.add_node("agent", agent)
  graph.add_node("tools", tools)
  graph.add_node("nudge", nudge)
  graph.add_edge(START, "agent")
  graph.add_conditional_edges("agent", after_agent, {"tools": "tools", "nudge": "nudge", END: END})
  graph.add_conditional_edges("tools", after_tools, {"agent": "agent", END: END})
  graph.add_edge("nudge", "agent")
  return graph.compile()


def run_investigation(incident: dict, model=None, runbooks=None, bundle=None, max_steps: int = MAX_STEPS) -> dict:
  """incident: service_name, raw_logs, and optionally telemetry (per-service feature rows),
  changes (recent deploy/config/flag/migration dicts) and at (when the alert fired)."""
  model = model or create_tool_model()
  ctx = IncidentContext(
    service_name=incident["service_name"],
    raw_logs=incident.get("raw_logs", ""),
    telemetry=incident.get("telemetry"),
    runbooks=runbooks or default_runbooks(),
    bundle=bundle,
    changes=incident.get("changes") or [],
    at=incident.get("at"),
  )
  trace: list[dict] = []
  opening = (
    f"Incident: alert on {ctx.service_name}. Telemetry available for {len(ctx.telemetry or [])} services. "
    f"Log excerpt has {len((ctx.raw_logs or '').splitlines())} lines. "
    f"{len(ctx.changes)} recent changes recorded. Investigate and submit a diagnosis."
  )
  started = time.time()
  state = {"messages": [SystemMessage(SYSTEM_PROMPT), HumanMessage(opening)]}
  graph = build_investigation_graph(model, ctx, trace)
  try:
    # Each step is an agent turn plus a tool turn, then one last agent turn.
    for state in graph.stream(state, {"recursion_limit": 2 * max_steps + 1}, stream_mode="values"):
      pass
  except GraphRecursionError:
    pass  # ran out of steps: reported as not completed, with what it did so far

  usage = {"input_tokens": 0, "output_tokens": 0}
  for message in state["messages"]:
    meta = getattr(message, "usage_metadata", None) if isinstance(message, AIMessage) else None
    if meta:
      usage["input_tokens"] += meta.get("input_tokens", 0)
      usage["output_tokens"] += meta.get("output_tokens", 0)
  return {
    "diagnosis": ctx.diagnosis,
    "completed": ctx.diagnosis is not None,
    "proposed_actions": ctx.proposals,
    "trace": trace,
    "tool_calls": len(trace),
    "usage": usage,
    "wall_time_s": round(time.time() - started, 1),
    "model": getattr(model, "model", "unknown"),
    "retrieval": getattr(ctx.runbooks, "mode", "unknown"),
  }
