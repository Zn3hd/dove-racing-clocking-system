"""Scan first, sign in after: QR claims timed at the scan, counted only once confirmed."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario, register, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def released_race(s, *entries):
    """Club race released 30 minutes ago; returns race id and {name: (entry, token)}."""
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "QR claims club"}).json()["id"]
    for user in ("member", "guest", "other"):
        assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])}).status_code == 201
    race = c.post("/races", headers=admin, json={**schedule(), "club_id": club, "name": "QR claim race",
                                                 "release_latitude": 10.0, "release_longitude": 125.6})
    assert race.status_code == 201, race.text
    race = race.json()["id"]
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    made = {}
    for name, pigeon, method in entries:
        entry = register(s, race, s[pigeon], method)
        token = None
        if method == "QR":
            issued = c.post("/clocking/qr/tokens", headers=admin, json={"entry_id": entry})
            assert issued.status_code == 201, issued.text
            token = issued.json()["token"]
        made[name] = (entry, token)
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {"id": race})
        db.execute(text("UPDATE race_entries SET distance_meters=30000 WHERE race_id=:id"), {"id": race})
    return race, made


def claim(c, entry, token, scan_id=None, source="web_camera"):
    return c.post("/clocking/qr/claims", json={"entry_id": entry, "token": token,
                                               "scan_id": str(scan_id or uuid4()), "capture_source": source})


def test_scan_before_sign_in_keeps_its_time_once_the_owner_confirms(scenario):
    s = scenario
    c = s["client"]
    admin, guest, other, member = (s["headers"](s[k]) for k in ("admin", "guest", "other", "member"))
    race, made = released_race(s, ("guest", "pigeon_guest", "QR"))
    entry, token = made["guest"]

    assert claim(c, entry, "x" * 48).status_code == 401
    scan_id = uuid4()
    first = claim(c, entry, token, scan_id)
    assert first.status_code == 202, first.text
    body = first.json()
    assert body["status"] == "pending" and body["official_result_created"] is False
    assert "owner" not in str(body).lower()  # Nothing about the owner is revealed.
    retry = claim(c, entry, token, scan_id)
    assert retry.json()["duplicate_request"] is True and retry.json()["received_at"] == body["received_at"]
    assert claim(c, entry, "y" * 48, scan_id).status_code == 409

    # Nothing counts until confirmed.
    assert c.get(f"/races/{race}/live", headers=admin).json()["qr_scans_awaiting_confirmation"] == 1
    with s["engine"].connect() as db:
        assert db.execute(text("SELECT count(*) FROM clocking_events WHERE entry_id=:e"), {"e": entry}).scalar_one() == 0

    pending = c.get("/clocking/qr/claims/pending", headers=guest).json()
    assert [p["claim_id"] for p in pending] == [body["claim_id"]]
    assert c.get("/clocking/qr/claims/pending", headers=other).json() == []
    path = f"/clocking/qr/claims/{body['claim_id']}/confirm"
    assert c.post(path).status_code == 401
    assert c.post(path, headers=other).status_code == 403
    assert c.post(path, headers=member).status_code == 403
    assert c.post(path, headers=admin).status_code == 403

    confirmed = c.post(path, headers=guest)
    assert confirmed.status_code == 200, confirmed.text
    event_id = confirmed.json()["event_id"]
    assert c.post(path, headers=guest).json()["duplicate_request"] is True
    with s["engine"].connect() as db:
        event = db.execute(text("""SELECT c.recorded_at,c.received_at,c.submitted_by,c.metadata,v.blocking_flags
            FROM clocking_events c JOIN clocking_event_validation v ON v.event_id=c.id WHERE c.id=:id"""),
            {"id": event_id}).mappings().one()
    from datetime import datetime
    scanned = datetime.fromisoformat(body["received_at"])
    assert event["recorded_at"] == scanned and event["received_at"] == scanned
    assert event["submitted_by"] == s["guest"] and event["metadata"]["scan_first"] is True
    assert event["blocking_flags"] == []

    # Receipt recovery works with the scan identifier.
    receipt = c.get(f"/clocking/qr/receipts/{scan_id}", headers=guest)
    assert receipt.status_code == 200 and receipt.json()["event_id"] == event_id
    review = c.post(f"/clocking/events/{event_id}/review", headers=admin,
                    json={"decision": "approve", "reason": "Checked scan-first arrival"})
    assert review.status_code == 200, review.text
    board = c.get(f"/races/{race}/leaderboard-preview", headers=admin).json()["entries"]
    assert [(r["leaderboard"], r["rank"], r["clocking_method"]) for r in board] == [("guest", 1, "QR")]


def test_unconfirmed_scans_expire_and_admins_can_see_them(scenario):
    s = scenario
    c = s["client"]
    admin, guest = s["headers"](s["admin"]), s["headers"](s["guest"])
    race, made = released_race(s, ("guest", "pigeon_guest", "QR"))
    entry, token = made["guest"]
    created = claim(c, entry, token).json()
    with s["engine"].begin() as db:
        db.execute(text("""UPDATE qr_scan_claims SET received_at=now()-interval '11 minutes',
            confirm_by=now()-interval '1 minute' WHERE id=:id"""), {"id": created["claim_id"]})
    late = c.post(f"/clocking/qr/claims/{created['claim_id']}/confirm", headers=guest)
    assert late.status_code == 409 and "not confirmed in time" in late.json()["detail"]
    assert c.get("/clocking/qr/claims/pending", headers=guest).json() == []
    listed = c.get(f"/clocking/qr/claims/race/{race}", headers=admin)
    assert listed.status_code == 200 and [r["status"] for r in listed.json()] == ["expired"]
    assert c.get(f"/clocking/qr/claims/race/{race}", headers=guest).status_code == 403
    live = c.get(f"/races/{race}/live", headers=admin).json()
    assert live["qr_scans_expired_unconfirmed"] == 1 and live["arrived_entries"] == 0


def test_claims_respect_entry_method_release_end_and_limits(scenario):
    s = scenario
    c = s["client"]
    race, made = released_race(s, ("guest", "pigeon_guest", "QR"), ("member", "pigeon_member", "RFID"))
    entry, token = made["guest"]
    # An RFID entry never accepts QR claims, even with another entry's valid token.
    assert claim(c, made["member"][0], token).status_code in (401, 409)
    for _ in range(5):
        assert claim(c, entry, token).status_code == 202
    assert claim(c, entry, token).status_code == 429
    with s["engine"].begin() as db:
        db.execute(text("""UPDATE races SET scheduled_release_at=now()-interval '2 hours',
            scheduled_end_at=now()-interval '1 second' WHERE id=:id"""), {"id": race})
        db.execute(text("DELETE FROM qr_scan_claims WHERE entry_id=:e"), {"e": entry})
    after_end = claim(c, entry, token)
    assert after_end.status_code == 409 and "scheduled race end" in after_end.json()["detail"]


def test_member_qr_birds_rank_on_the_member_leaderboard(scenario):
    s = scenario
    c = s["client"]
    admin, member = s["headers"](s["admin"]), s["headers"](s["member"])
    race, made = released_race(s, ("member", "pigeon_member", "QR"), ("guest", "pigeon_guest", "QR"))
    entry, token = made["member"]
    assert [e["entry_id"] for e in c.get("/clocking/qr/entries", headers=member).json()] == [entry]
    created = claim(c, entry, token, source="usb_qr").json()
    confirmed = c.post(f"/clocking/qr/claims/{created['claim_id']}/confirm", headers=member)
    assert confirmed.status_code == 200, confirmed.text
    event_id = confirmed.json()["event_id"]
    assert c.post(f"/clocking/events/{event_id}/review", headers=admin,
                  json={"decision": "approve", "reason": "Member QR checked in person"}).status_code == 200
    preview = c.get(f"/races/{race}/leaderboard-preview", headers=admin).json()["entries"]
    assert [(r["leaderboard"], r["clocking_method"], r["rank"]) for r in preview] == [("member", "QR", 1)]
    live = c.get(f"/races/{race}/live", headers=admin).json()["entries"]
    assert [(r["leaderboard"], r["rank"]) for r in live] == [("member", 1)]
    # Signed-in members can also scan directly, as guests can.
    direct = c.post("/clocking/qr/scans", headers=member, json={
        "entry_id": entry, "token": token, "idempotency_key": str(uuid4())})
    assert direct.status_code == 202, direct.text
