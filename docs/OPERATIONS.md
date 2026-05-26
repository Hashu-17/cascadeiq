# Operations Runbook

## Fault injection

Each demo service exposes `GET/POST/DELETE /fault`. Faults expire after
`duration_seconds`.

```bash
# scenario catalogue
curl localhost:8000/api/faults/scenarios
curl -X POST localhost:8000/api/faults/scenarios/auth-outage

# custom fault
curl -X POST localhost:8000/api/faults/payment-service \
  -H 'Content-Type: application/json' \
  -d '{"kind": "latency", "latency_ms": 2500, "duration_seconds": 60}'

# clear
curl -X DELETE localhost:8000/api/faults/payment-service
```

| Scenario | Expected detection | Expected root cause |
| --- | --- | --- |
| `auth-outage` | auth-service and payment-service error rate | auth-service (payment cascading) |
| `auth-error-burst` | auth-service and payment-service error rate | auth-service |
| `payment-latency` | payment-service high latency | payment-service |
| `payment-errors` | payment-service error rate | payment-service |

The **Services & Faults** tab of the console runs the same scenarios.

## Investigating an incident

1. **Correlations** tab, or `GET /api/correlations`: which services fail together and which one is upstream.
2. Incident detail, or `GET /api/incident/{id}/rca`: root cause service, dependency path, evidence and recommendation.
3. *Open OpenTelemetry trace in Jaeger*: spans for ingestion, correlation and analysis; probe spans continue into the demo services.
4. Grafana *CascadeIQ Operations*: error rate, latency, detections and fault injections over time.
5. `GET /api/state/incidents`: live Redis view used by the detector.

## Useful endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/telemetry/status` | Collector targets, cycles and last run |
| `GET /api/telemetry/services` | Health per service from the rolling window |
| `POST /api/telemetry/ingest` | Push external samples and run detection |
| `GET /api/topology` | Dependency graph used for correlation |
| `GET /api/ops/overview` | Environment, links, AI mode and state backend |
| `GET /metrics` | Prometheus exposition |

## Alerting

Prometheus evaluates `infrastructure/prometheus/alerts.yml` and sends firing
alerts to Alertmanager (port 9093), which forwards them to
`POST /api/alerts/webhook`. Recent alerts: `GET /api/alerts`.

| Alert | Fires when |
| --- | --- |
| `ServiceDown` | `cascadeiq_service_up == 0` for 30s |
| `HighApiErrorRate` | error rate above 30% for 30s |
| `HighApiLatency` | p95 latency above 1.5s for 1m |
| `CorrelatedFailure` | correlated incident clusters exist |

`ServiceDown` suppresses the other two alerts for the same service. Add Slack
notifications by following the comment in `infrastructure/alertmanager/alertmanager.yml`.

Test the rules: `promtool test rules infrastructure/prometheus/alerts.test.yml`.
