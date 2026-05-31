# Architecture

```
            probes (traceparent)                 /fault
 collector ----------------------> payment-service ----> auth-service
     |                                   |   (HTTP, OTel spans)   |
     v                                   v                        v
 telemetry store --> failure detector --> ingestion pipeline --> workflow engine
                                             |                     |  correlation context
                                             |                     |  LangGraph or heuristic agents
                                             v                     v
                                   Redis incident state       root cause analysis
                                   PostgreSQL incidents        (stored on workflow)
```

## Telemetry ingestion

`backend/telemetry/collector.py` runs inside the API process. Every
`TELEMETRY_INTERVAL_SECONDS` it issues `TELEMETRY_PROBES_PER_CYCLE` requests to
each target, recording status code, latency, error text and the OpenTelemetry
trace id. Samples can also be pushed with `POST /api/telemetry/ingest`.

## API failure detection

`backend/telemetry/detector.py` evaluates each service's rolling window:

| Kind | Condition | Severity |
| --- | --- | --- |
| `SERVICE_UNAVAILABLE` | last N probes unreachable | CRITICAL |
| `API_ERROR_RATE` | 5xx/unreachable ratio above threshold | HIGH, CRITICAL above 80% |
| `HIGH_LATENCY` | p95 latency above threshold | HIGH |

A detection opens an incident unless one is already active for the same service
and kind, or a Redis cooldown key is still set.

## Correlation

`backend/correlation/` links active incidents that are within
`CORRELATION_WINDOW_SECONDS` of each other and whose services are related in the
dependency graph. In each cluster the root is the failing service none of whose
own dependencies are failing, so `auth-service` is chosen over
`payment-service` even when the payment failure is detected first.

## Reasoning graph

`backend/ai/graph.py` is a LangGraph state graph with a conditional route:

```
START -> classify --confident, known fault--> model_verdict -> END
             \--otherwise--> description -> log_analysis -> deployment_analysis -> synthesize -> END
```

`classify` checks the fault catalogue ([fault-catalogue.md](fault-catalogue.md)) for
explicit evidence in the logs and recent change events, then runs the root-cause model
trained on RCAEval (`backend/ml/`, [root-cause-classifier.md](root-cause-classifier.md))
on the incident's per-service telemetry in ~17 ms. A verdict above the 0.6 confidence
gate on a known fault is final and no LLM is called. Low confidence, an unknown fault or no telemetry sends
the incident to the Ollama specialists, with the model's suspects in their prompts
and its answer kept as one of the hypotheses. With `AI_ENABLED=false` the same
gate decides between the model verdict and the rule-based agents.

## Investigation agent

`backend/worker.py` consumes the Redis `incident_queue`. Incidents the classify node
didn't settle, and every CRITICAL one, go to a second LangGraph graph: a tool loop
where the LLM queries the model's ranking, per-service metrics, logs, signatures,
change events and runbooks, then submits a diagnosis. Proposed remediations wait for
a human (`POST /api/workflows/{id}/actions/{i}`). See [investigation-agent.md](investigation-agent.md).

## Change events

CI/CD posts deploys, config pushes, flag flips and migrations to `POST /api/changes`.
Changes in the 30 minutes before an incident feed the catalogue (a bad deploy is
errors right after a deploy) and the deployment specialist's prompt.

## Root cause analysis

`backend/rca/analyzer.py` combines the workflow's leading hypothesis with the
correlation cluster. Incidents downstream of the root are marked `cascading`
with the dependency path; the root incident lists its blast radius. The LangGraph
synthesis prompt receives the same correlation context. Without correlated incidents,
a root-cause model verdict on another service also marks the alert as a symptom of it.

## Incident state

PostgreSQL is the system of record. Redis (`backend/incident_state.py`) holds the live view:

| Key | Type | Contents |
| --- | --- | --- |
| `cascadeiq:incident:<id>` | hash | status, service, workflow, root cause |
| `cascadeiq:incidents:active` | set | active incident ids |
| `cascadeiq:service:<name>:active` | set | active incident ids per service |
| `cascadeiq:cooldown:<service>:<kind>` | string (TTL) | detector de-duplication |
| `cascadeiq:incident-events` | pub/sub | state change events |

## Tracing and metrics

- Spans exported over OTLP/HTTP to Jaeger from the backend and both demo services
- Spans for ingestion, correlation, each LangGraph node and each probe
- Incidents store `trace_id`; the console links to the trace in Jaeger
- `/metrics` serves Prometheus counters, gauges and histograms used by the dashboard and alert rules
