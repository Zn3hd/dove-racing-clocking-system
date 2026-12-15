"""/health/ready: the endpoint uptime monitors and the race-day keep-alive call.

Unlike /health it reaches the database, so pinging it keeps both the web service and the
free database awake before and during a race (arrival time is the server receipt time).
"""
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def fresh_engine(monkeypatch):
    from app import database
    monkeypatch.setattr(database, "_engine", None)
    monkeypatch.setattr(database, "_factory", None)
    return monkeypatch


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required")
def test_ready_reaches_the_database(fresh_engine):
    fresh_engine.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    from app.main import app
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok" and body["database"] == "ok"
    assert body["official_clocking_enabled"] is False
    assert response.headers["cache-control"] == "no-store"


def test_ready_is_503_without_revealing_why(fresh_engine):
    # Nothing listens on this port. Depending on the system the connection is refused at once
    # or never answered; either way the connect timeout must turn it into a prompt 503.
    import time
    secret = "do-not-show-this-password"
    fresh_engine.setenv("DATABASE_URL", f"postgresql+psycopg://monitor:{secret}@127.0.0.1:1/nowhere")
    fresh_engine.setenv("DB_CONNECT_TIMEOUT", "2")
    from app.main import app
    started = time.perf_counter()
    response = TestClient(app).get("/health/ready")
    assert time.perf_counter() - started < 10, "an unreachable database must not hang requests"
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable",
                               "official_clocking_enabled": False}
    assert secret not in response.text and "127.0.0.1" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_ready_is_503_when_the_database_is_not_configured(fresh_engine):
    fresh_engine.delenv("DATABASE_URL", raising=False)
    from app.main import app
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


@pytest.mark.parametrize("value,expected", [(None, 15), ("5", 5), (" 30 ", 30)])
def test_connect_timeout_setting(monkeypatch, value, expected):
    from app.database import connect_timeout_seconds
    if value is None:
        monkeypatch.delenv("DB_CONNECT_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("DB_CONNECT_TIMEOUT", value)
    assert connect_timeout_seconds() == expected


@pytest.mark.parametrize("value", ["0", "121", "-1", "1.5", "soon"])
def test_connect_timeout_rejects_bad_values(monkeypatch, value):
    from app.database import connect_timeout_seconds
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", value)
    with pytest.raises(RuntimeError, match="DB_CONNECT_TIMEOUT"):
        connect_timeout_seconds()


def test_plain_health_still_answers_without_a_database(fresh_engine):
    fresh_engine.delenv("DATABASE_URL", raising=False)
    from app.main import app
    assert TestClient(app).get("/health").status_code == 200
