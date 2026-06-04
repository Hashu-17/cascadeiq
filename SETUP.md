# CascadeIQ Setup & Development Guide

## Prerequisites

- Docker & Docker Compose v2
- Node.js 18+ (for local development)
- Python 3.11+ (for local development)

## Initial Setup

### Using Docker Compose (Recommended)

1. **Start all services**:
   ```bash
   docker compose up -d --build
   ```

2. **Verify services are healthy**:
   ```bash
   docker compose ps
   ```

3. **Access the application**:
   - Operations console: http://localhost:3000
   - Backend API: http://localhost:8000
   - API Documentation: http://localhost:8000/docs
   - Grafana: http://localhost:3001 (anonymous viewer, `admin`/`admin` to edit)
   - Prometheus: http://localhost:9090
   - Jaeger: http://localhost:16686
   - PostgreSQL: localhost:5432
   - Redis: localhost:6379

### Local Development

**Backend**:
```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt
cd backend
AI_ENABLED=false uvicorn main:app --reload
```

Defaults: PostgreSQL on localhost if `psycopg2` is installed, otherwise SQLite.
Incident state falls back to in-memory when Redis is down.

**Frontend**:
```bash
cd frontend
npm install
npm start
```

The development server proxies `/api` to `http://localhost:8000`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `TELEMETRY_TARGETS` | empty | `name=url,...` probe endpoints for continuous ingestion |
| `TELEMETRY_INTERVAL_SECONDS` | `5` | Collector cycle |
| `DETECTION_ERROR_RATE` | `0.3` | Error ratio that opens an incident |
| `DETECTION_LATENCY_P95_MS` | `1500` | p95 latency that opens an incident |
| `DETECTION_COOLDOWN_SECONDS` | `180` | Suppress repeat detections per service and kind |
| `SERVICE_DEPENDENCIES` | payment -> auth, redis, postgres | `svc:dep|dep,...` topology for correlation |
| `CORRELATION_WINDOW_SECONDS` | `600` | Max gap between correlated incidents |
| `FAULT_TARGETS` | demo services | `name=base-url,...` services exposing `/fault` |
| `AI_ENABLED` | `true` | Run the LangGraph reasoning graph |
| `AI_REQUIRED` | `false` | Fail the workflow instead of falling back to heuristics |
| `LANGGRAPH_MODEL` | `qwen2.5:7b` | Ollama model for the specialists and the investigation agent |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Runbook retrieval; TF-IDF if it isn't pulled |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | OTLP/HTTP endpoint, e.g. `http://jaeger:4318` |

## Testing

```bash
pytest                                   # backend unit and API tests
cd frontend && npm test -- --watchAll=false
python scripts/e2e_fault_injection.py    # against a running compose stack
```

Set `REDIS_URL` to run the Redis state tests against a real server and
`DATABASE_URL` to test against PostgreSQL.

## Troubleshooting

- **Port already in use**: Change ports in docker-compose.yml
- **Database connection errors**: Ensure PostgreSQL is running and healthy
- **Redis connection errors**: `/api/ops/overview` reports `incident_state_backend: memory` until Redis is reachable
- **No traces in Jaeger**: check `OTEL_EXPORTER_OTLP_ENDPOINT` on the backend and demo services

## Observability

- Scrape interval: 5s (backend, payment-service, auth-service)
- Alert rules: `infrastructure/prometheus/alerts.yml`
- Grafana: Prometheus + Jaeger datasources, *CascadeIQ Operations* dashboard (provisioned)

## Local AI Reasoning

```bash
AI_ENABLED=true docker compose --profile ai up -d
docker compose exec ollama ollama pull qwen2.5:7b
docker compose exec ollama ollama pull nomic-embed-text
```

With an NVIDIA GPU, add `-f docker-compose.yml -f docker-compose.gpu.yml` to the `up` command.

The `ai` profile also starts the worker that runs the investigation agent
([docs/investigation-agent.md](docs/investigation-agent.md)). If Ollama is
unreachable, analysis falls back to the rule-based agents and the error is
logged in the workflow trace.
