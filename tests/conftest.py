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

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    from database import Base, engine

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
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
