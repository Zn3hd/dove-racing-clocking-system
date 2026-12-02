"""Member self-registration with chairman approval (ADR 0008, phase A)."""
import os

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)

PASSWORD = "Join-request-password-2026"


@pytest.fixture(autouse=True)
def roomy_sign_up_budget(monkeypatch):
    """These tests share one client address; the per-minute sign-up budget is tested via consume()."""
    monkeypatch.setenv("REGISTER_IP_LIMIT", "1000")
    monkeypatch.setenv("REGISTER_ACCOUNT_LIMIT", "1000")


def club(s):
    created = s["client"].post("/clubs", headers=s["headers"](s["admin"]), json={"name": "Join club"})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def sign_up(s, club_id, email, **extra):
    body = {"club_id": club_id, "full_name": "New Flyer", "email": email, "password": PASSWORD,
            "loft_name": "Hilltop Loft", **extra}
    reply = s["client"].post("/auth/register", json=body)
    if reply.status_code == 202:
        with s["engine"].connect() as db:
            s["extra_user_ids"].append(db.execute(text("SELECT id FROM users WHERE email=:e"), {"e": email.lower()}).scalar_one())
    return reply


def login(s, email, password=PASSWORD):
    return s["client"].post("/auth/login", json={"email": email, "password": password})


def test_sign_up_waits_for_the_chairman_then_approval_gives_access(scenario):
    s = scenario; c = s["client"]; admin = s["headers"](s["admin"])
    club_id = club(s)
    assert {"id": club_id, "name": "Join club"} in c.get("/auth/register/clubs").json()

    reply = sign_up(s, club_id, "New.Flyer@Example.test", phone="0917 000 0000",
                    latitude=9.79, longitude=125.49, message="I race from Placer")
    assert reply.status_code == 202 and reply.json()["status"] == "pending"
    # Pending: the right password learns it is waiting; a wrong one learns nothing.
    assert login(s, "new.flyer@example.test").status_code == 403
    assert "waiting" in login(s, "new.flyer@example.test").json()["detail"]
    assert login(s, "new.flyer@example.test", "wrong-password-123").json()["detail"] == "Invalid email or password"
    # Same email again is refused.
    assert sign_up(s, club_id, "new.flyer@example.test").status_code == 409

    path = f"/clubs/{club_id}/join-requests"
    assert c.get(path).status_code == 401
    assert c.get(path, headers=s["headers"](s["member"])).status_code == 403
    pending = c.get(path, headers=admin).json()
    assert len(pending) == 1 and pending[0]["loft_name"] == "Hilltop Loft" and pending[0]["message"] == "I race from Placer"
    request_id = pending[0]["id"]

    approved = c.post(f"{path}/{request_id}/approve", headers=admin, json={"role": "member"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["loft_id"] is not None
    assert c.post(f"{path}/{request_id}/approve", headers=admin, json={"role": "member"}).status_code == 409
    assert c.get(path, headers=admin).json() == []

    session = login(s, "new.flyer@example.test")
    assert session.status_code == 200
    token = {"Authorization": "Bearer " + session.json()["access_token"]}
    me = c.get("/auth/me", headers=token).json()
    assert me["role"] == "member"
    overview = c.get("/member/overview", headers=token)
    assert overview.status_code == 200
    with s["engine"].connect() as db:
        loft = db.execute(text("SELECT name, verified_at FROM lofts WHERE user_id=:u"), {"u": approved.json()["user_id"]}).mappings().one()
        actions = db.execute(text("SELECT action FROM audit_logs WHERE entity_id=:id ORDER BY created_at"), {"id": request_id}).scalars().all()
    assert loft["name"] == "Hilltop Loft" and loft["verified_at"] is None  # the club still verifies the location
    assert actions == ["join_request.created", "join_request.approved"]


def test_declined_request_cannot_sign_in_and_sees_the_reason(scenario):
    s = scenario; c = s["client"]; admin = s["headers"](s["admin"])
    club_id = club(s)
    assert sign_up(s, club_id, "declined@example.test").status_code == 202
    request_id = c.get(f"/clubs/{club_id}/join-requests", headers=admin).json()[0]["id"]
    path = f"/clubs/{club_id}/join-requests/{request_id}"
    assert c.post(f"{path}/decline", headers=admin, json={"reason": "  "}).status_code == 422
    assert c.post(f"{path}/decline", headers=admin, json={"reason": "Not a club member"}).status_code == 200
    reply = login(s, "declined@example.test")
    assert reply.status_code == 403 and reply.json()["detail"].endswith("Not a club member")
    assert c.post(f"{path}/approve", headers=admin, json={"role": "guest"}).status_code == 409


def test_sign_up_validates_input(scenario):
    s = scenario
    club_id = club(s)
    assert sign_up(s, club_id, "short@example.test", password="short").status_code == 422
    assert sign_up(s, club_id, "not-an-email").status_code == 422
    assert sign_up(s, club_id, "half@example.test", latitude=9.8).status_code == 422
    assert sign_up(s, "00000000-0000-4000-8000-000000000000", "noclub@example.test").status_code == 404
    assert sign_up(s, club_id, "blank@example.test", loft_name="   ").status_code == 422
