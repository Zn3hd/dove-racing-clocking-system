from fastapi.testclient import TestClient
from app.main import app
from app.auth import hash_password, verify_password

client = TestClient(app)

def test_password_hashing():
    digest = hash_password("very-long-demo-password")
    assert digest != "very-long-demo-password"
    assert verify_password("very-long-demo-password", digest)
    assert not verify_password("incorrect-password", digest)

def test_me_requires_authentication():
    response = client.get("/auth/me")
    assert response.status_code == 401

def test_participant_creation_requires_authentication():
    response = client.post("/participants", json={
        "full_name": "Example", "email": "example@example.test",
        "password": "long-example-password", "role": "guest"})
    assert response.status_code == 401

def test_loft_verification_requires_authentication():
    response = client.post("/lofts/00000000-0000-0000-0000-000000000001/verify")
    assert response.status_code == 401


# --- Session refresh (pure token logic; database-backed flow is in test_session_revocation) ---
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.auth import (ALGORITHM, SESSION_MAX_AGE, issue_session, refreshable_auth_time,
                      token_expiry)

NOW = datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc)


@pytest.fixture
def signing_env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "k" * 64)
    return "k" * 64


def test_token_expiry_is_capped_by_absolute_session_limit():
    assert token_expiry(NOW, NOW) == NOW + timedelta(minutes=30)
    late = NOW - SESSION_MAX_AGE + timedelta(minutes=10)
    assert token_expiry(NOW, late) == NOW + timedelta(minutes=10)


def test_issued_session_carries_original_sign_in_time(signing_env):
    started = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    session = issue_session("00000000-0000-0000-0000-000000000001", 4, started)
    claims = jwt.decode(session["access_token"], signing_env, algorithms=[ALGORITHM],
                        issuer="dove-racing")
    assert claims["auth_time"] == int(started.timestamp())
    assert claims["sv"] == 4
    assert session["token_type"] == "bearer"
    assert 1795 <= session["expires_in"] <= 1800


def test_fresh_login_lifetime_is_thirty_minutes(signing_env):
    assert issue_session("00000000-0000-0000-0000-000000000001")["expires_in"] == 1800


@pytest.mark.parametrize("claim", [None, "1700000000", 1.5, True])
def test_refresh_rejects_tokens_without_valid_sign_in_time(claim):
    with pytest.raises(HTTPException) as error:
        refreshable_auth_time(claim, NOW)
    assert error.value.status_code == 401


def test_refresh_rejects_future_and_expired_sessions():
    for started in (NOW + timedelta(minutes=5), NOW - SESSION_MAX_AGE):
        with pytest.raises(HTTPException) as error:
            refreshable_auth_time(int(started.timestamp()), NOW)
        assert error.value.status_code == 401


def test_refresh_accepts_session_within_limit():
    started = NOW - timedelta(hours=11)
    assert refreshable_auth_time(int(started.timestamp()), NOW) == started


def test_refresh_requires_authentication():
    assert client.post("/auth/refresh").status_code == 401
