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

PostgreSQL is the system of record. Redis (`backend/incident_state.py`) holds
the live view: one hash per incident, active sets per service, detector
cooldowns and a `cascadeiq:incident-events` pub/sub channel.

## Tracing and metrics

The backend and demo services export OpenTelemetry spans over OTLP/HTTP to
Jaeger. Ingestion, correlation, each LangGraph node and every probe produce
spans, and incidents keep the trace id so the console links straight to Jaeger.
`/metrics` exposes Prometheus counters, gauges and histograms that back the
Grafana dashboard and alert rules.
