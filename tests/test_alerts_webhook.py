import pytest

from api.routes.alerts import clear_alerts

PAYLOAD = {
    "receiver": "cascadeiq",
    "status": "firing",
    "alerts": [
        {
            "status": "firing",
            "labels": {"alertname": "ServiceDown", "service": "auth-service", "severity": "critical"},
            "annotations": {"summary": "auth-service is unreachable from the telemetry collector"},
            "startsAt": "2026-05-27T10:00:00Z",
            "fingerprint": "abc123",
        },
        {
            "status": "resolved",
            "labels": {"alertname": "HighApiLatency", "service": "payment-service", "severity": "high"},
            "annotations": {},
        },
    ],
}


@pytest.fixture(autouse=True)
def reset_alerts():
    clear_alerts()


def test_webhook_stores_alerts_newest_first(client):
    response = client.post("/api/alerts/webhook", json=PAYLOAD)
    assert response.json() == {"received": 2}

    alerts = client.get("/api/alerts").json()
    assert alerts["count"] == 2
    assert alerts["alerts"][0]["alertname"] == "HighApiLatency"
    assert alerts["alerts"][1]["service"] == "auth-service"
    assert alerts["alerts"][1]["summary"].startswith("auth-service is unreachable")


def test_webhook_counts_alerts_in_prometheus(client):
    client.post("/api/alerts/webhook", json=PAYLOAD)
    metrics = client.get("/metrics").text
    assert 'cascadeiq_alerts_received_total{alertname="ServiceDown",severity="critical",status="firing"}' in metrics


def test_webhook_tolerates_extra_alertmanager_fields(client):
    payload = {**PAYLOAD, "version": "4", "groupKey": "{}:{}", "externalURL": "http://alertmanager:9093"}
    assert client.post("/api/alerts/webhook", json=payload).status_code == 200


def test_webhook_rejects_malformed_payload(client):
    assert client.post("/api/alerts/webhook", json={"alerts": "nope"}).status_code == 422
