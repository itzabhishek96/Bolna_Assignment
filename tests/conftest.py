import pytest
from fastapi.testclient import TestClient

from app.db import pool
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_db(client):
    with pool.connection() as conn:
        conn.execute("TRUNCATE call_events, calls")
    yield
