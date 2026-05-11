import importlib.util
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import faults.client as fault_client

SERVICES = Path(__file__).resolve().parents[1] / "infrastructure" / "docker"


def _load_service(name):
    spec = importlib.util.spec_from_file_location(f"demo_{name.replace('-', '_')}", SERVICES / name / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def auth_service():
    return _load_service("auth-service")


def test_demo_service_outage_and_recovery(auth_service):
    service = TestClient(auth_service.app)
    assert service.get("/api/verify").status_code == 200

    injected = service.post("/fault", json={"kind": "outage", "duration_seconds": 30}).json()
    assert injected["fault"]["kind"] == "outage"
    assert service.get("/api/verify").status_code == 503
    assert service.get("/health").status_code == 200

    service.delete("/fault")
    assert service.get("/api/verify").status_code == 200
    assert "demo_requests_total" in service.get("/metrics").text


def test_demo_service_error_rate_fault(auth_service):
    service = TestClient(auth_service.app)
    service.post("/fault", json={"kind": "error", "error_rate": 1.0})
    assert service.get("/api/verify").status_code == 500
    assert service.post("/fault", json={"kind": "error", "error_rate": 2}).status_code == 422


def test_payment_fails_through_auth_dependency(monkeypatch):
    payment = _load_service("payment-service")
    monkeypatch.setattr(payment, "AUTH_SERVICE_URL", "http://127.0.0.1:9")
    response = TestClient(payment.app).get("/api/pay")
    assert response.status_code == 502
    assert "auth dependency" in response.json()["detail"]


def test_backend_proxies_fault_injection(client, monkeypatch):
    calls = []

    def fake_request(method, url, json=None, headers=None, timeout=None):
        calls.append((method, url, json))
        return httpx.Response(200, json={"service": "auth-service", "fault": json},
                              request=httpx.Request(method, url))

    monkeypatch.setattr(fault_client.httpx, "request", fake_request)
    result = client.post("/api/faults/scenarios/auth-outage").json()
    assert result["expected_root_service"] == "auth-service"
    assert calls[0][:2] == ("POST", "http://auth.test/fault")
    assert calls[0][2]["kind"] == "outage"

    client.delete("/api/faults/auth-service")
    assert calls[-1][0] == "DELETE"


def test_fault_api_errors(client, monkeypatch):
    assert client.post("/api/faults/scenarios/nope").status_code == 404
    assert client.post("/api/faults/unknown-service", json={"kind": "outage"}).status_code == 404

    def unreachable(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(fault_client.httpx, "request", unreachable)
    assert client.post("/api/faults/auth-service", json={"kind": "outage"}).status_code == 502
    states = client.get("/api/faults").json()["services"]
    assert states["auth-service"]["reachable"] is False
