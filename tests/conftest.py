import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "backend", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

_DB_FILE = Path(tempfile.gettempdir()) / f"cascadeiq-test-{os.getpid()}.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_DB_FILE.as_posix()}")
os.environ.setdefault("AI_ENABLED", "false")
os.environ.setdefault("TELEMETRY_ENABLED", "false")
os.environ.setdefault("DETECTION_MIN_SAMPLES", "4")
os.environ.setdefault("FAULT_TARGETS", "payment-service=http://payment.test,auth-service=http://auth.test")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    from database import Base, engine
    from incident_state import PREFIX, incident_state
    from telemetry.store import telemetry_store

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    telemetry_store.clear()
    incident_state._memory.clear()
    incident_state._cooldowns.clear()
    if os.getenv("REDIS_URL"):
        client = incident_state._redis()
        keys = list(client.scan_iter(f"{PREFIX}:*"))
        if keys:
            client.delete(*keys)
    yield


@pytest.fixture
def db_session():
    from database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as test_client:
        yield test_client
