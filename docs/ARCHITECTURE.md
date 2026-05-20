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

## Root cause analysis

`backend/rca/analyzer.py` combines the workflow's leading hypothesis with the
correlation cluster. Incidents downstream of the root are marked `cascading`
with the dependency path; the root incident lists its blast radius. The LangGraph
synthesis prompt receives the same correlation context.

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
