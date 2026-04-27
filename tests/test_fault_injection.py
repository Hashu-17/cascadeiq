import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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

