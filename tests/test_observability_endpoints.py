from observability.tracing import current_trace_id, span


def test_prometheus_endpoint_exposes_text_metrics(client):
    client.get("/health")
    client.post("/api/simulate/db-outage")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert 'cascadeiq_http_requests_total{method="POST",route="/api/simulate/{scenario}",status="200"}' in body
    assert "cascadeiq_incidents_created_total" in body
    assert "cascadeiq_workflows_total" in body


def test_metrics_summary_keeps_json_view(client):
    client.get("/health")
    summary = client.get("/api/metrics/summary").json()
    assert summary["request_count"] >= 1


def test_spans_produce_trace_ids():
    with span("test.operation", component="pytest"):
        trace_id = current_trace_id()
    assert trace_id and len(trace_id) == 32
    assert current_trace_id() is None


def test_ops_overview_lists_tool_links(client):
    overview = client.get("/api/ops/overview").json()
    assert set(overview["links"]) == {"grafana", "prometheus", "jaeger", "alertmanager"}
    assert overview["ai"]["enabled"] is False
