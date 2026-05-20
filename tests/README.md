# Tests

```bash
pytest                                    # from the repo root
REDIS_URL=redis://localhost:6379 pytest   # Redis-backed state
DATABASE_URL=postgresql://... pytest      # PostgreSQL
```

Defaults: SQLite, in-memory incident state, `AI_ENABLED=false` (rule-based agents only).

| File | Covers |
| --- | --- |
| `test_failure_detection.py` | error rate, latency and availability detection |
| `test_correlation.py` | dependency graph, clustering and RCA attribution |
| `test_telemetry_api.py` | telemetry ingestion to incident, correlation and RCA over the API |
| `test_telemetry_collector.py` | continuous probing with trace propagation |
| `test_fault_injection.py` | demo service faults and the fault API |
| `test_incident_state.py` | Redis incident state and memory fallback |
| `test_observability_endpoints.py` | Prometheus exposition and tracing |
| `test_workflow_execution.py` | workflow engine, AI fallback and failure handling |

Frontend tests: `cd frontend && npm test -- --watchAll=false`.
End-to-end: `python scripts/e2e_fault_injection.py` against a running stack.
