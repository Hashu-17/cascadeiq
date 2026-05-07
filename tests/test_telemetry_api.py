def _batch(service, codes, endpoint="/api/pay", error="HTTP 502 auth dependency failed"):
    return {"samples": [
        {"service_name": service, "endpoint": endpoint, "status_code": code, "latency_ms": 25,
         "error": error if code >= 500 or code == 0 else None}
        for code in codes
    ]}


def test_pushed_failures_open_incident_once(client):
    detections = client.post("/api/telemetry/ingest", json=_batch("payment-service", [502] * 6)).json()
    assert detections[0]["kind"] == "API_ERROR_RATE"
    assert detections[0]["incident_id"]

    again = client.post("/api/telemetry/ingest", json=_batch("payment-service", [502] * 2)).json()
    assert again[0]["incident_id"] is None

    incidents = client.get("/api/incidents").json()
    assert len(incidents) == 1
    incident = incidents[0]
    assert incident["incident_metadata"]["source"] == "telemetry"
    assert incident["workflow_status"] == "TRIAGED"
    assert incident["incident_metadata"]["trace_id"]


def test_service_health_reports_degraded_service(client):
    client.post("/api/telemetry/ingest", json=_batch("payment-service", [200, 200, 500, 500]))
    health = {h["service_name"]: h for h in client.get("/api/telemetry/services").json()}
    assert health["payment-service"]["status"] == "degraded"
    assert health["payment-service"]["error_rate"] == 0.5


def test_cascading_failure_correlates_and_attributes_root_cause(client):
    client.post("/api/telemetry/ingest",
                json=_batch("auth-service", [503] * 6, endpoint="/api/verify", error="auth-service outage injected"))
    client.post("/api/telemetry/ingest", json=_batch("payment-service", [502] * 6))

    correlations = client.get("/api/correlations").json()
    assert len(correlations) == 1
    assert correlations[0]["root_service"] == "auth-service"
    assert correlations[0]["impacted_services"] == ["payment-service"]

    payment = client.get("/api/incidents/by-service/payment-service").json()[0]
    rca = client.get(f"/api/incident/{payment['incident_id']}/rca").json()
    assert rca["cascading"] is True
    assert rca["root_cause_service"] == "auth-service"
    assert payment["rca"]["root_cause_service"] == "auth-service"


def test_live_state_follows_incident_lifecycle(client):
    client.post("/api/telemetry/ingest", json=_batch("payment-service", [500] * 6))
    state = client.get("/api/state/incidents").json()
    assert state["count"] == 1
    incident_id = state["incidents"][0]["incident_id"]
    assert state["incidents"][0]["workflow_status"] == "TRIAGED"

    client.patch(f"/api/incident/{incident_id}/status", params={"status": "resolved"})
    assert client.get("/api/state/incidents").json()["count"] == 0
    assert client.get(f"/api/state/incidents/{incident_id}").json()["status"] == "RESOLVED"


def test_invalid_status_is_rejected(client):
    response = client.post("/api/simulate/api-failure")
    incident_id = response.json()["incident_id"]
    assert client.patch(f"/api/incident/{incident_id}/status", params={"status": "bogus"}).status_code == 422
