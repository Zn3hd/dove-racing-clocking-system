"""Club rings, pigeon registration by ring label, race entry requests and approvals."""
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def club_with_rings(s, count=3):
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "Ring club"}).json()["id"]
    for user in ("member", "guest"):
        assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])}).status_code == 201
    prefix = f"T{uuid4().hex[:6].upper()}-"
    batch = c.post("/rings/batches", headers=admin, json={"club_id": club, "prefix": prefix, "start": 1, "count": count})
    assert batch.status_code == 201, batch.text
    rings = batch.json()["rings"]
    return club, prefix, rings


def code_of(ring):
    return json.loads(ring["qr_payload"])["code"]


def test_ring_batches_create_one_time_labels(scenario):
    s = scenario
    c, admin, member = s["client"], s["headers"](s["admin"]), s["headers"](s["member"])
    club, prefix, rings = club_with_rings(s)
    assert [r["ring_number"] for r in rings] == [f"{prefix}0001", f"{prefix}0002", f"{prefix}0003"]
    payload = json.loads(rings[0]["qr_payload"])
    assert payload["type"] == "ring" and payload["ring"] == rings[0]["ring_number"] and rings[0]["qr_png_base64"]
    again = c.post("/rings/batches", headers=admin, json={"club_id": club, "prefix": prefix, "start": 3, "count": 2})
    assert again.status_code == 409
    assert c.post("/rings/batches", headers=member, json={"prefix": "X-", "start": 1, "count": 1}).status_code == 403
    assert c.post("/rings/batches", headers=admin, json={"prefix": "X-", "start": 1, "count": 101}).status_code == 422
    listed = c.get("/rings", headers=admin).json()
    assert [r["status"] for r in listed if r["ring_number"].startswith(prefix)] == ["available"] * 3
    assert all("code" not in key for row in listed for key in row)  # Codes are never listed.
    with s["engine"].connect() as db:
        stored = db.execute(text("SELECT code_hash FROM club_rings WHERE id=:id"), {"id": rings[0]["id"]}).scalar_one()
    assert stored != code_of(rings[0]) and len(stored) == 64

    found = c.post("/rings/lookup", headers=admin, json={"code": code_of(rings[0])})
    assert found.status_code == 200 and found.json()["ring_number"] == rings[0]["ring_number"]
    reissued = c.post(f"/rings/{rings[0]['id']}/label", headers=admin)
    assert reissued.status_code == 200
    assert c.post("/rings/lookup", headers=admin, json={"code": code_of(rings[0])}).status_code == 404
    assert c.post("/rings/lookup", headers=admin, json={"code": code_of(reissued.json())}).status_code == 200


def test_member_registers_a_pigeon_by_scanning_and_admin_approves(scenario):
    s = scenario
    c = s["client"]
    admin, member, guest, other = (s["headers"](s[k]) for k in ("admin", "member", "guest", "other"))
    _, _, rings = club_with_rings(s)
    ring, code = rings[0], code_of(rings[0])

    assert c.put(f"/rings/{ring['id']}/rfid", headers=admin, json={"uid": f"CHIP-{ring['id']}"}).status_code == 200
    assert c.put(f"/rings/{rings[1]['id']}/rfid", headers=admin, json={"uid": f"CHIP-{ring['id']}"}).status_code == 409

    assert c.post("/member/rings/register", headers=member, json={"code": "z" * 32}).status_code == 404
    assert c.post("/member/rings/register", headers=other, json={"code": code}).status_code == 403
    assert c.post("/member/rings/register", headers=admin, json={"code": code}).status_code == 403
    requested = c.post("/member/rings/register", headers=member, json={"code": code, "pigeon_name": " Kidlat "})
    assert requested.status_code == 201, requested.text
    assert requested.json()["ring_number"] == ring["ring_number"]
    assert c.post("/member/rings/register", headers=guest, json={"code": code}).status_code == 409

    queue = c.get("/registration-requests", headers=admin).json()["pigeon_registrations"]
    assert [(q["ring_number"], q["pigeon_name"], q["loft_verified"]) for q in queue] == [(ring["ring_number"], "Kidlat", True)]
    with s["engine"].begin() as db:
        db.execute(text("UPDATE lofts SET verified_at=NULL WHERE id=:id"), {"id": s["loft_member"]})
    unverified = c.post(f"/registration-requests/pigeons/{requested.json()['id']}/approve", headers=admin)
    assert unverified.status_code == 409 and "Verify" in unverified.json()["detail"]
    with s["engine"].begin() as db:
        db.execute(text("UPDATE lofts SET verified_at=now() WHERE id=:id"), {"id": s["loft_member"]})
    assert c.post(f"/registration-requests/pigeons/{requested.json()['id']}/approve", headers=member).status_code == 403
    approved = c.post(f"/registration-requests/pigeons/{requested.json()['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    pigeon = approved.json()["pigeon_id"]
    with s["engine"].connect() as db:
        row = db.execute(text("""SELECT p.official_ring_number,p.name,p.loft_id,rr.uid,r.status
            FROM pigeons p JOIN rfid_rings rr ON rr.pigeon_id=p.id AND rr.revoked_at IS NULL
            JOIN club_rings r ON r.pigeon_id=p.id WHERE p.id=:id"""), {"id": pigeon}).mappings().one()
    assert dict(row) == {"official_ring_number": ring["ring_number"], "name": "Kidlat", "loft_id": s["loft_member"],
                         "uid": f"CHIP-{ring['id']}", "status": "assigned"}
    mine = c.get("/member/registrations", headers=member).json()["pigeon_registrations"]
    assert mine[0]["status"] == "approved"
    assert c.post(f"/registration-requests/pigeons/{requested.json()['id']}/approve", headers=admin).status_code == 409


def test_rejected_registration_returns_the_ring(scenario):
    s = scenario
    c, admin, guest = s["client"], s["headers"](s["admin"]), s["headers"](s["guest"])
    _, _, rings = club_with_rings(s, 1)
    request = c.post("/member/rings/register", headers=guest, json={"code": code_of(rings[0])}).json()
    path = f"/registration-requests/pigeons/{request['id']}/reject"
    assert c.post(path, headers=admin, json={}).status_code == 422
    assert c.post(path, headers=admin, json={"reason": "Ring belongs to another loft"}).status_code == 200
    mine = c.get("/member/registrations", headers=guest).json()["pigeon_registrations"]
    assert (mine[0]["status"], mine[0]["decision_reason"]) == ("rejected", "Ring belongs to another loft")
    status = [r["status"] for r in c.get("/rings", headers=admin).json() if r["id"] == rings[0]["id"]]
    assert status == ["available"]


def test_race_entry_requests_need_approval(scenario):
    s = scenario
    c = s["client"]
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))
    club, _, _ = club_with_rings(s, 1)
    race = c.post("/races", headers=admin, json={**schedule(), "club_id": club, "name": "Request race",
                                                 "release_latitude": 10.0, "release_longitude": 125.6}).json()["id"]
    body = {"race_id": race, "pigeon_id": str(s["pigeon_member"]), "expected_method": "RFID"}
    assert c.post("/member/entry-requests", headers=member, json=body).status_code == 409  # Still a draft.
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    assert [r["id"] for r in c.get("/member/open-races", headers=member).json()] == [race]
    assert c.post("/member/entry-requests", headers=guest, json=body).status_code == 422  # Guests use QR.
    assert c.post("/member/entry-requests", headers=guest,
                  json={**body, "expected_method": "QR"}).status_code == 404  # Not the guest's pigeon.
    requested = c.post("/member/entry-requests", headers=member, json=body)
    assert requested.status_code == 201, requested.text
    assert c.post("/member/entry-requests", headers=member, json=body).status_code == 409

    queue = c.get("/registration-requests", headers=admin).json()["entry_requests"]
    assert [(q["race_name"], q["expected_method"]) for q in queue] == [("Request race", "RFID")]
    approved = c.post(f"/registration-requests/entries/{requested.json()['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    entries = c.get(f"/races/{race}/entries", headers=admin).json()
    assert [e["pigeon_id"] for e in entries] == [str(s["pigeon_member"])]
    assert c.post("/member/entry-requests", headers=member, json=body).status_code == 409  # Already entered.

    guest_body = {"race_id": race, "pigeon_id": str(s["pigeon_guest"]), "expected_method": "QR"}
    guest_request = c.post("/member/entry-requests", headers=guest, json=guest_body).json()
    reject = c.post(f"/registration-requests/entries/{guest_request['id']}/reject", headers=admin,
                    json={"reason": "Late entry after basketing"})
    assert reject.status_code == 200
    mine = c.get("/member/registrations", headers=guest).json()["entry_requests"]
    assert (mine[0]["status"], mine[0]["decision_reason"]) == ("rejected", "Late entry after basketing")

    again = c.post("/member/entry-requests", headers=guest, json=guest_body).json()
    assert c.post(f"/member/entry-requests/{again['id']}/cancel", headers=guest).status_code == 200
    assert c.post(f"/registration-requests/entries/{again['id']}/approve", headers=admin).status_code == 409
