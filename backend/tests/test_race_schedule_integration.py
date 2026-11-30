"""Race schedule: start roles and window, rescheduling rules, automatic close."""
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario, register, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def at(delta):
    return (datetime.now(timezone.utc) + delta).isoformat()


def club_race(s, **fields):
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "Schedule club"}).json()["id"]
    for user in ("member", "guest"):
        assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])}).status_code == 201
    created = c.post("/races", headers=admin, json={
        "club_id": club, "name": "Scheduled race", "release_latitude": 10.0,
        "release_longitude": 125.6, **fields})
    assert created.status_code == 201, created.text
    return club, created.json()["id"]


def test_registration_opens_only_with_a_future_schedule(scenario):
    s = scenario
    c, admin = s["client"], s["headers"](s["admin"])
    _, race = club_race(s)
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 409
    bad = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": at(timedelta(hours=2)), "scheduled_end_at": at(timedelta(hours=1))})
    assert bad.status_code == 422
    naive = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": "2030-01-01T06:00:00", "scheduled_end_at": "2030-01-01T18:00:00"})
    assert naive.status_code == 422
    past = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": at(-timedelta(hours=1)), "scheduled_end_at": at(timedelta(hours=1))})
    assert past.status_code == 422
    # Draft scheduling needs no reason.
    ok = c.put(f"/races/{race}/schedule", headers=admin, json=schedule())
    assert ok.status_code == 200, ok.text
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200


def test_only_chairman_or_race_director_can_start_within_the_window(scenario):
    s = scenario
    c = s["client"]
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))
    _, race = club_race(s, **schedule(release_in=timedelta(hours=2)))
    assert c.put(f"/races/{race}/director", headers=admin, json={"user_id": str(s["guest"])}).status_code == 422
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200

    assert c.post(f"/races/{race}/activate", headers=member).status_code == 403
    assert c.post(f"/races/{race}/activate", headers=guest).status_code == 403
    early = c.post(f"/races/{race}/activate", headers=admin)
    assert early.status_code == 409 and "30 minutes" in early.json()["detail"]

    assert c.put(f"/races/{race}/director", headers=admin, json={"user_id": str(s["member"])}).status_code == 200
    assert [r["id"] for r in c.get("/races/directing", headers=member).json()] == [race]
    view = c.get(f"/races/{race}/schedule", headers=member).json()
    assert view["is_race_official"] is True and view["can_start"] is False
    assert view["race_director"]["id"] == str(s["member"])

    # A delayed or moved release needs a reason once registration is open.
    move = {"scheduled_release_at": at(timedelta(minutes=5)), "scheduled_end_at": at(timedelta(hours=10))}
    assert c.put(f"/races/{race}/schedule", headers=member, json=move).status_code == 422
    assert c.put(f"/races/{race}/schedule", headers=guest,
                 json={**move, "reason": "Truck left early"}).status_code == 403
    moved = c.put(f"/races/{race}/schedule", headers=member, json={**move, "reason": "Truck left early"})
    assert moved.status_code == 200, moved.text
    assert c.get(f"/races/{race}/schedule", headers=member).json()["can_start"] is True

    started = c.post(f"/races/{race}/activate", headers=member)
    assert started.status_code == 200, started.text
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 409
    assert c.put(f"/races/{race}/director", headers=admin, json={"user_id": None}).status_code == 409


def test_after_start_the_end_can_only_be_extended_with_a_reason(scenario):
    s = scenario
    c, admin, member = s["client"], s["headers"](s["admin"]), s["headers"](s["member"])
    times = schedule()
    _, race = club_race(s, **times)
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    current = c.get(f"/races/{race}/schedule", headers=admin).json()
    release, end = current["scheduled_release_at"], current["scheduled_end_at"]
    later = (datetime.fromisoformat(end) + timedelta(hours=3)).isoformat()
    earlier = (datetime.fromisoformat(end) - timedelta(hours=3)).isoformat()

    moved_release = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": at(timedelta(hours=1)), "scheduled_end_at": later, "reason": "Rain at release site"})
    assert moved_release.status_code == 409
    shortened = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": release, "scheduled_end_at": earlier, "reason": "Close it sooner please"})
    assert shortened.status_code == 409
    no_reason = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": release, "scheduled_end_at": later})
    assert no_reason.status_code == 422
    extended = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": release, "scheduled_end_at": later, "reason": "Headwind, birds are late"})
    assert extended.status_code == 200, extended.text

    history = c.get(f"/races/{race}/schedule", headers=member).json()["changes"]
    assert history[0]["reason"] == "Headwind, birds are late" and history[0]["race_status"] == "active"
    assert history[-1]["race_status"] == "draft" and history[-1]["reason"] is None
    with s["engine"].connect() as db:
        actions = db.execute(text("SELECT action FROM audit_logs WHERE entity_id=:id ORDER BY id"),
                             {"id": race}).scalars().all()
    assert "race.rescheduled" in actions and "race.activated" in actions


def provision(s, race):
    c, admin = s["client"], s["headers"](s["admin"])
    token = c.post(f"/devices/{s['device']}/provision", headers=admin)
    assert token.status_code == 200, token.text
    return lambda: c.post(f"/devices/{s['device']}/arrivals",
                          headers={"X-Device-Token": token.json()["device_token"]},
                          json={"message_id": str(uuid4()), "race_id": race, "ring_uid": f"RFID-{s['ring']}"})


def end_now(s, race):
    with s["engine"].begin() as db:
        db.execute(text("""UPDATE races SET scheduled_release_at=now()-interval '2 hours',
            scheduled_end_at=now()-interval '1 second' WHERE id=:id"""), {"id": race})


def test_clocking_closes_automatically_at_the_scheduled_end(scenario):
    s = scenario
    c, admin = s["client"], s["headers"](s["admin"])
    _, race = club_race(s, **schedule())
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    register(s, race, s["pigeon_member"], "RFID")
    arrive = provision(s, race)
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    end_now(s, race)

    # Refused even before anything has closed the race row.
    late = arrive()
    assert late.status_code == 409 and "scheduled race end" in late.json()["detail"]

    live = c.get(f"/races/{race}/live", headers=admin).json()
    assert live["race_status"] == "closed" and live["schedule"]["status"] == "closed"
    with s["engine"].connect() as db:
        row = db.execute(text("SELECT status,closed_at=scheduled_end_at FROM races WHERE id=:id"),
                         {"id": race}).one()
        logged = db.execute(text("""SELECT count(*) FROM audit_logs
            WHERE entity_id=:id AND action='race.closed_at_scheduled_end' AND actor_id IS NULL"""),
            {"id": race}).scalar_one()
    assert tuple(row) == ("closed", True) and logged == 1
    assert arrive().status_code == 409
    assert c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": at(-timedelta(hours=2)), "scheduled_end_at": at(timedelta(hours=2)),
        "reason": "Reopen after closing"}).status_code == 409


def test_early_close_is_refused_while_pigeons_are_still_flying(scenario):
    s = scenario
    c, admin = s["client"], s["headers"](s["admin"])
    _, race = club_race(s, **schedule())
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    register(s, race, s["pigeon_member"], "RFID")
    arrive = provision(s, race)
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {"id": race})
        db.execute(text("UPDATE race_entries SET distance_meters=30000 WHERE race_id=:id"), {"id": race})
    refused = c.post(f"/races/{race}/close", headers=admin)
    assert refused.status_code == 409 and "1 registered pigeon" in refused.json()["detail"]
    assert arrive().status_code == 202
    assert c.post(f"/races/{race}/close", headers=admin).status_code == 200


def test_only_the_chairman_chooses_the_race_director(scenario):
    s = scenario
    c = s["client"]
    club, race = club_race(s, **schedule())
    president = uuid4()
    s["extra_user_ids"].append(president)
    with s["engine"].begin() as db:
        db.execute(text("""INSERT INTO users(id,role_code,full_name,email,password_hash)
            VALUES (:id,'president','Club President',:email,'x')"""),
            {"id": president, "email": f"{president}@example.test"})
        db.execute(text("""INSERT INTO club_memberships(club_id,user_id,club_role)
            VALUES (:club,:id,'admin')"""), {"club": club, "id": president})
    headers = s["headers"](president)
    body = {"user_id": str(s["member"])}
    assert c.put(f"/races/{race}/director", headers=headers, json=body).status_code == 403
    assert c.get(f"/races/{race}/schedule", headers=headers).json()["can_assign_director"] is False
    created = c.post("/races", headers=headers, json={**schedule(), "club_id": club, "name": "President race",
        "release_latitude": 10.0, "release_longitude": 125.6, "race_director_id": str(s["member"])})
    assert created.status_code == 403
    chairman = s["headers"](s["admin"])
    assert c.get(f"/races/{race}/schedule", headers=chairman).json()["can_assign_director"] is True
    assert c.put(f"/races/{race}/director", headers=chairman, json=body).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("DELETE FROM club_memberships WHERE user_id=:id"), {"id": president})
