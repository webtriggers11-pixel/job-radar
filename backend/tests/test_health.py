from fastapi.testclient import TestClient

from app.db import get_engine, make_engine
from app.main import app


def test_health_ok(migrated_engine):
    app.dependency_overrides[get_engine] = lambda: migrated_engine
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_database_down():
    # Port 1 on localhost refuses at once: no real network call.
    dead = make_engine("postgresql+psycopg://u:p@127.0.0.1:1/none")
    app.dependency_overrides[get_engine] = lambda: dead
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"
