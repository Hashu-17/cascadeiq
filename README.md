# CascadeIQ

Incident response platform for containerised services. Detects API failures
from live telemetry, correlates them across service dependencies and runs root
cause analysis with LangGraph.

## Features

- Continuous telemetry collection and API failure detection (error rate, latency, availability)
- Cross-service failure correlation using a service dependency graph
- Root-cause model trained on the RCAEval benchmark (360 real microservice failures): finds the
  faulty service behind an alert and its fault type, 0.90 top-1 on a system it never saw
- Fault catalogue of 22 signatures with explicit evidence (expired certs, DNS, pool exhaustion,
  bad deploys and migrations via CI/CD change events), no training needed
- LangGraph routing: confident model verdicts are final, the rest go to Ollama specialist agents,
  with rule-based agents as fallback
- Investigation agent: a LangGraph tool loop on Ollama that checks metrics, logs, changes and runbooks
  for uncertain incidents and proposes fixes a human must approve
- Fault injection for the demo services (`auth-service`, `payment-service`)
- Fault-injection lab: a five-service shop where 19 real faults (expired TLS cert, full disk,
  postgres deadlock, exhausted pool, renamed column, ...) are recorded in RCAEval's format
- OpenTelemetry tracing (Jaeger), Prometheus metrics, Grafana dashboards
- Live incident state in Redis, history in PostgreSQL
- Alertmanager routing for the Prometheus alert rules
- Terraform for the Google Cloud host, Caddy with automatic HTTPS, Trivy and CodeQL scanning

## Quick start

```bash
docker compose up -d --build
```

| Service | URL |
| --- | --- |
| Console | http://localhost:3000 |
| API docs | http://localhost:8000/docs |
| Grafana | http://localhost:3001 |
| Prometheus | http://localhost:9090 |
| Jaeger | http://localhost:16686 |

Inject a failure:

```bash
curl -X POST localhost:8000/api/faults/scenarios/auth-outage
curl localhost:8000/api/correlations
```

## Stack

| Layer | Tech |
| --- | --- |
| API | FastAPI, SQLAlchemy, PostgreSQL, Redis |
| ML | scikit-learn (random forest, logistic regression, isolation forest), pandas |
| Reasoning | LangGraph, Ollama (`qwen2.5:7b`) |
| Observability | OpenTelemetry, Jaeger, Prometheus, Grafana |
| Frontend | React, nginx |

## Docs

- [SETUP.md](SETUP.md) - local development, configuration, tests
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/root-cause-classifier.md](docs/root-cause-classifier.md) - the trained model: data, features, evaluation
- [docs/fault-catalogue.md](docs/fault-catalogue.md) - signatures and change events
- [docs/investigation-agent.md](docs/investigation-agent.md) - the tool-using agent and human approval
- [docs/OPERATIONS.md](docs/OPERATIONS.md) - fault injection and investigation
- [deploy/README.md](deploy/README.md) - deployment, HTTPS
- [deploy/terraform/README.md](deploy/terraform/README.md) - Google Cloud host

## CI/CD

| Workflow | Purpose |
| --- | --- |
| `CI` | lint, config validation, image builds |
| `Testing` | pytest, Jest, end-to-end fault injection |
| `Security` | Trivy secret and vulnerability scans, dependency review |
| `CodeQL` | static analysis for Python and JavaScript |
| `Deploy` | GHCR images, staging / production rollout |
