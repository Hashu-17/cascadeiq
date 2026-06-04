# Investigation Agent

Code: `backend/investigation/`, `backend/worker.py`. Model: any Ollama model with tool calling (default `qwen2.5:7b`).

## Where it sits

```
POST /api/incident, /api/simulate/{scenario}, telemetry detector
  -> reasoning graph (in the request)
       classify: fault catalogue + root-cause model (~20 ms)
         confident, known fault -> model verdict          route: model
         otherwise              -> LLM specialists         route: llm (or heuristic with AI off)
  -> Redis incident_queue
  -> worker: route != model, or severity CRITICAL?
       no  -> left as triaged
       yes -> AGENT_INVESTIGATING -> investigation graph (Ollama, tools)
              -> AWAITING_APPROVAL (if it proposed actions) or TRIAGED
              -> AGENT_FAILED (LLM unreachable, etc.)
  -> a human approves or rejects each action: POST /api/workflows/{id}/actions/{i}
```

The request path answers every incident. The agent goes deeper on the ones the fast path couldn't settle: on unseen systems the root-cause model is right 78% of the time above the 0.6 gate and 53% below it, so the low-confidence cases are where investigation pays off.

The specialists in the request path each get one prompt and return one hypothesis. The agent decides what to look at next, step by step, and can say "unknown".

## The graph

```
START -> agent --tool calls--> tools --diagnosis submitted--> END
           ^                     |
           +---------------------+
agent --no tool calls--> nudge (once) -> agent, then END
```

A LangGraph `StateGraph` over chat messages. `agent` is `ChatOllama.bind_tools(...)`; `tools` runs the calls against one incident's data and returns `ToolMessage`s. It ends when `submit_diagnosis` is called, after one nudge if the model stops calling tools, or at 10 steps (the recursion limit), reported as not completed.

## Tools

| Tool | What it returns |
|---|---|
| `rank_suspects` | the trained model's top 3 services and fault probabilities |
| `get_service_metrics(service)` | how each metric of one service changed after the alert, and its rank among all services |
| `compare_services(metric)` | top 5 services by change in one metric, to tell a local anomaly from one that spread |
| `search_logs(query, service?)` | matching lines from the incident's log excerpt, including stack traces |
| `find_signatures` | known fault signatures in the logs and recent changes ([fault-catalogue.md](fault-catalogue.md)) |
| `recent_changes(service?)` | deploys, config pushes, flag flips and migrations in the 30 minutes before the alert |
| `search_runbooks(query)` | RAG over `investigation/runbooks/*.md`: Ollama embeddings (`nomic-embed-text`), TF-IDF fallback |
| `propose_action(action, target, reason)` | records a remediation from a fixed list. **Never executes anything.** |
| `submit_diagnosis(service, fault, confidence, evidence)` | the structured final answer; ends the loop. `fault` is a model label, a signature id, or `unknown` |

Design choices:
- **The trained model is a tool, not a competitor.** The agent starts from its ranking and verifies it, rather than re-deriving everything from raw numbers, which small LLMs are bad at.
- **"Unknown" is a valid answer.** Forcing one of a fixed set of labels produces confident wrong answers.
- **Changes first.** Most incidents follow a change.
- **Structured output through a tool call** (`submit_diagnosis`) instead of parsing free text.
- **Actions come from a fixed list and need human approval.** An LLM that can restart production on its own is the first thing a reviewer will reject.
- **Out of the request path.** A 7B model on CPU takes minutes; the API never waits on it.

## Running it

```bash
AI_ENABLED=true docker compose --profile ai up -d --build
docker compose exec ollama ollama pull qwen2.5:7b
docker compose exec ollama ollama pull nomic-embed-text   # optional; TF-IDF otherwise
docker compose logs -f worker
```

- **NVIDIA GPU:** add `-f docker-compose.gpu.yml` (needs the NVIDIA Container Toolkit).
- **Mac:** Docker has no GPU access, so Ollama in a container is CPU-only and slow. Run Ollama natively and set `OLLAMA_BASE_URL=http://host.docker.internal:11434`.
- **8 GB RAM:** `LANGGRAPH_MODEL=qwen2.5:3b`.

## Evaluating it

The agent is compared with the trained model on RCAEval cases from a system the model **did not train on**:

```bash
cd backend
pip install -r requirements-dev.txt
python -m ml.rcaeval download
python -m investigation.evaluate --system tt --per-fault 3
```

Output: `backend/ml/reports/agent_eval_<system>_<model>.json`:
- service / fault / end-to-end accuracy for the model, the agent, and the **hybrid** (model when confident, agent otherwise)
- the same split for low-confidence cases only, which is where the agent is supposed to help
- completion rate, whether the agent looked at the true root service, mean tool calls, latency and tokens

No numbers yet: they depend on the model and the hardware, and they haven't been run.

## Interview angle

- **Why an agent at all?** The model ranks; it can't check its own answer. The agent checks the top suspect's own metrics, whether the anomaly is local or spread, the logs and the runbook. That's what an on-call engineer does in the first 10 minutes.
- **Why not only the agent?** Minutes per incident instead of milliseconds, and LLMs don't give calibrated confidence. The model handles volume; the agent handles the hard cases.
- **Why LangGraph?** Two graphs with real control flow: the reasoning graph branches on the model's confidence, and the agent is a loop that ends on a tool call, a nudge or a step limit. Each node is an OpenTelemetry span.
- **Why local Ollama?** Logs and metrics never leave the network, no per-call cost, runs offline. The trade-off is weaker tool use than hosted frontier models; the evaluation measures how much weaker.
