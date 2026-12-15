import os
import tempfile

# Isolate tests from any real data or configuration before the app is imported.
os.environ["ARIA_DATA_DIR"] = tempfile.mkdtemp()
os.environ["AI_PROVIDER"] = "offline"
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "")

import itertools

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app
from app.routers.auth import _failures

_counter = itertools.count()


@pytest.fixture(scope="session")
def server():
    if os.getenv("TEST_DATABASE_URL"):
        with engine.begin() as conn:
            Base.metadata.drop_all(conn)
            conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    with TestClient(app) as client:  # runs migrations
        yield client


@pytest.fixture
def make_user(server):
    def make(**settings):
        _failures.clear()
        client = TestClient(app)
        r = client.post("/api/auth/register", json={"name": "Asha", "email": f"u{next(_counter)}@example.com",
                                                    "password": "correct-horse", "timezone": "Asia/Kolkata"})
        assert r.status_code == 201, r.text
        if settings:
            assert client.patch("/api/settings", json=settings).status_code == 200
        return client
    return make


@pytest.fixture
def user(make_user):
    return make_user()
