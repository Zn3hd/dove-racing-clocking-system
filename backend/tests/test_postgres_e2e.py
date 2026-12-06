"""End-to-end API tests against a real disposable PostgreSQL database.

CI provisions PostgreSQL and applies the actual schema before this suite.
Tests use unique UUIDs and remove their own rows in FK-safe order.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from app.main import app
from app.auth import hash_password, issue_token

def schedule(release_in=timedelta(minutes=5), length=timedelta(days=1)):
    """Race schedule fields: release soon (inside the start window), end a day later."""
    release = datetime.now(timezone.utc) + release_in
    return {"scheduled_release_at": release.isoformat(), "scheduled_end_at": (release + length).isoformat()}


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL required for PostgreSQL integration tests"
)

@pytest.fixture
def scenario(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET_KEY", "integration-test-only-secret-" + "x"*64)
    from app import database
    database._engine = None
    database._factory = None
    engine = create_engine(url)
    admin, guest, other, member = [uuid4() for _ in range(4)]
    loft_guest, loft_other, loft_member = [uuid4() for _ in range(3)]
    pigeon_guest, pigeon_other, pigeon_member = [uuid4() for _ in range(3)]
    device, ring = uuid4(), uuid4()
    with engine.begin() as db:
        for uid, role in [(admin,"chairman"),(guest,"guest"),(other,"guest"),(member,"member")]:
            db.execute(text("""INSERT INTO users(id,role_code,full_name,email,password_hash)
                VALUES (:id,:role,'Test Account',:email,:password)"""),
                {"id":uid,"role":role,"email":f"{uid}@example.test","password":hash_password("integration-password-123")})
        for loft, uid in [(loft_guest,guest),(loft_other,other),(loft_member,member)]:
            db.execute(text("""INSERT INTO lofts(id,user_id,name,latitude,longitude,verified_at,verified_by)
                VALUES (:id,:uid,'Test Loft',9.8,125.5,now(),:admin)"""),
                {"id":loft,"uid":uid,"admin":admin})
        for pid, loft in [(pigeon_guest,loft_guest),(pigeon_other,loft_other),(pigeon_member,loft_member)]:
            db.execute(text("""INSERT INTO pigeons(id,loft_id,official_ring_number,status)
                VALUES (:id,:loft,:ring,'active')"""),
                {"id":pid,"loft":loft,"ring":f"TEST-{pid}"})
        db.execute(text("""INSERT INTO rfid_rings(id,pigeon_id,uid)
            VALUES (:id,:pigeon,:uid)"""),{"id":ring,"pigeon":pigeon_member,"uid":f"RFID-{ring}"})
        db.execute(text("""INSERT INTO devices(id,loft_id,device_identifier)
            VALUES (:id,:loft,:identifier)"""),
            {"id":device,"loft":loft_member,"identifier":f"SIM-{device}"})
    data = locals().copy()
    data["engine"] = engine
    data["client"] = TestClient(app)
    data["headers"] = lambda uid: {"Authorization":f"Bearer {issue_token(uid)}"}
    data["extra_user_ids"] = []
    yield data
    # Remove all test-created rows, including audited events, before accounts.
    with engine.begin() as db:
        ids = [admin,guest,other,member] + data["extra_user_ids"]
        pigeon_ids = db.execute(text("""SELECT p.id FROM pigeons p JOIN lofts l ON l.id=p.loft_id
            WHERE l.user_id=ANY(:ids)"""), {"ids": ids}).scalars().all()
        device_ids = db.execute(text("SELECT d.id FROM devices d JOIN lofts l ON l.id=d.loft_id WHERE l.user_id=ANY(:ids)"), {"ids": ids}).scalars().all()
        db.execute(text("DELETE FROM audit_logs WHERE actor_id = ANY(:ids)"), {"ids":ids})
        db.execute(text("DELETE FROM messenger_account_links WHERE user_id = ANY(:ids)"), {"ids":ids})
        db.execute(text("""DELETE FROM guest_arrival_verifications WHERE verified_by = ANY(:ids)"""), {"ids":ids})
        db.execute(text("DELETE FROM device_gateway_messages WHERE device_id=ANY(:devices)"), {"devices":device_ids})
        db.execute(text("DELETE FROM device_gateway_credentials WHERE device_id=ANY(:devices)"), {"devices":device_ids})
        db.execute(text("""DELETE FROM clocking_reviews WHERE reviewed_by = ANY(:ids)"""), {"ids":ids})
        db.execute(text("""DELETE FROM clocking_event_sources WHERE event_id IN (SELECT id FROM clocking_events WHERE submitted_by = ANY(:ids) OR device_id=ANY(:devices))"""), {"ids":ids,"devices":device_ids})
        db.execute(text("""DELETE FROM clocking_events WHERE submitted_by = ANY(:ids) OR device_id=ANY(:devices)"""), {"ids":ids,"devices":device_ids})
        db.execute(text("""DELETE FROM qr_tokens WHERE pigeon_id = ANY(:ids)"""),
                   {"ids":pigeon_ids})
        db.execute(text("""DELETE FROM race_entries WHERE pigeon_id = ANY(:ids)"""),
                   {"ids":pigeon_ids})
        db.execute(text("DELETE FROM races WHERE created_by = :id"), {"id":admin})
        db.execute(text("DELETE FROM join_requests WHERE user_id = ANY(:ids) OR club_id IN (SELECT id FROM clubs WHERE created_by=:id)"), {"ids":ids,"id":admin})
        db.execute(text("DELETE FROM club_memberships WHERE club_id IN (SELECT id FROM clubs WHERE created_by=:id)"), {"id":admin})
        db.execute(text("DELETE FROM clubs WHERE created_by=:id"), {"id":admin})
        db.execute(text("DELETE FROM devices WHERE id=ANY(:devices)"), {"devices":device_ids})
        db.execute(text("DELETE FROM rfid_rings WHERE pigeon_id=ANY(:ids)"), {"ids":pigeon_ids})
        db.execute(text("DELETE FROM pigeons WHERE id = ANY(:ids)"),
                   {"ids":pigeon_ids})
        db.execute(text("DELETE FROM lofts WHERE user_id = ANY(:ids)"), {"ids":ids})
        db.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids":ids})
    engine.dispose()
    database._engine = None
    database._factory = None

def test_club_creation_membership_and_access(scenario):
    s = scenario
    client = s["client"]
    admin = s["headers"](s["admin"])
    guest = s["headers"](s["guest"])
    assert client.get("/clubs").status_code == 401
    assert client.get("/clubs", headers=guest).status_code == 403
    assert client.post("/clubs", headers=admin, json={"name": "  "}).status_code == 422
    created = client.post("/clubs", headers=admin, json={"name": "  Test Club  "})
    assert created.status_code == 201, created.text
    club = created.json()["id"]
    assert created.json()["name"] == "Test Club"
    assert client.post("/clubs", headers=admin, json={"name": "Second Club"}).status_code == 409
    listed = client.get("/clubs", headers=admin)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [club]
    path = f"/clubs/{club}/members"
    initial = client.get(path, headers=admin)
    assert initial.status_code == 200
    assert [(row["id"], row["club_role"]) for row in initial.json()] == [(str(s["admin"]), "admin")]
    for user, role in [(s["member"], "member"), (s["guest"], "guest")]:
        payload = {"user_id": str(user)}
        added = client.post(path, headers=admin, json=payload)
        assert added.status_code == 201, added.text
        assert added.json()["role"] == role
        assert client.post(path, headers=admin, json=payload).status_code == 409
    assert client.get(path, headers=guest).status_code == 403
    assert client.post(path, headers=guest, json={"user_id": str(s["other"])}).status_code == 403
    assert client.post(path, headers=admin, json={"user_id": str(uuid4())}).status_code == 422
    assert client.post(path, headers=admin, json={"user_id": str(s["admin"])}).status_code == 422
    def add_same_guest(_):
        with TestClient(app) as concurrent_client:
            return concurrent_client.post(path, headers=admin,
                                          json={"user_id": str(s["other"])}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(add_same_guest, range(2))) == [201, 409]
    # Global administrator privileges alone do not grant another club's access.
    with s["engine"].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {"id": s["other"]})
        db.execute(text("UPDATE users SET status='inactive' WHERE id=:id"), {"id": s["member"]})
    outsider = s["headers"](s["other"])
    assert client.get("/clubs", headers=outsider).json() == []
    assert client.get(path, headers=outsider).status_code == 403
    assert client.post(path, headers=outsider, json={"user_id": str(s["guest"])}).status_code == 403
    assert client.post(path, headers=admin, json={"user_id": str(s["member"])}).status_code == 422
    with s["engine"].connect() as db:
        actions = db.execute(text("SELECT action FROM audit_logs WHERE actor_id=:id AND entity_type='club'"),
                             {"id": s["admin"]}).scalars().all()
    assert sorted(actions) == ["club.created"] + ["club.member_added"] * 3


def test_race_club_isolation_and_legacy_ownership(scenario):
    s = scenario
    client = s["client"]
    admin = s["headers"](s["admin"])
    outsider = s["headers"](s["other"])
    with s["engine"].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {"id": s["other"]})
    legacy = make_race(s)
    assert client.post(f"/races/{legacy}/activate", headers=outsider).status_code == 403
    created = client.post("/clubs", headers=admin, json={"name": "Race Test Club"})
    assert created.status_code == 201, created.text
    club = created.json()["id"]
    race_payload = {**schedule(), "name": "Scoped race", "release_latitude": 10, "release_longitude": 125.6}
    assert client.post("/races", headers=outsider, json=race_payload).status_code == 403
    scoped = client.post("/races", headers=admin, json=race_payload)
    assert scoped.status_code == 201, scoped.text
    race = scoped.json()["id"]
    assert scoped.json()["club_id"] == club
    assert client.get("/races", headers=outsider).json() == []
    assert {r["id"] for r in client.get("/races", headers=admin).json()} == {legacy, race}
    for suffix in ("open", "activate", "close", "finalize"):
        assert client.post(f"/races/{race}/{suffix}", headers=outsider).status_code == 403
    for path in (f"/races/{race}/entries", f"/races/{race}/leaderboard-preview",
                 f"/clocking/events?race_id={race}"):
        assert client.get(path, headers=outsider).status_code == 403
    assert client.post(f"/races/{race}/open", headers=admin).status_code == 200
    entry_payload = {"pigeon_id": str(s["pigeon_guest"]), "expected_method": "QR"}
    assert client.post(f"/races/{race}/entries", headers=outsider, json=entry_payload).status_code == 403
    assert client.post(f"/races/{race}/entries", headers=admin, json=entry_payload).status_code == 422
    assert client.post(f"/clubs/{club}/members", headers=admin,
                       json={"user_id": str(s["guest"])}).status_code == 201
    entry = register(s, race, s["pigeon_guest"], "QR")
    assert client.post("/clocking/qr/tokens", headers=outsider,
                       json={"entry_id": entry}).status_code == 403
    token = client.post("/clocking/qr/tokens", headers=admin, json={"entry_id": entry})
    assert token.status_code == 201, token.text
    assert client.post(f"/races/{race}/activate", headers=admin).status_code == 200
    scan = client.post("/clocking/qr/scans", headers=s["headers"](s["guest"]), json={
        "entry_id": entry, "token": token.json()["token"], "idempotency_key": str(uuid4())})
    assert scan.status_code == 202, scan.text
    event = scan.json()["event_id"]
    assert client.get(f"/clocking/events/{event}/source", headers=outsider).status_code == 403
    assert client.get(f"/clocking/events/{event}/source", headers=admin).status_code == 200
    assert client.post(f"/clocking/events/{event}/review", headers=outsider,
                       json={"decision": "approve", "reason": "Test review evidence"}).status_code == 403
    assert client.post(f"/clocking/events/{event}/guest-verification", headers=outsider, json={
        "decision": "confirmed", "ring_number_seen": "TEST", "evidence_note": "Test physical evidence"
    }).status_code == 403
    assert client.post("/clocking/rfid/simulate", headers=outsider, json={
        "race_id": race, "device_id": str(s["device"]), "rfid_uid": "TEST",
        "idempotency_key": str(uuid4())}).status_code == 403


def test_club_participant_asset_management(scenario):
    s = scenario
    c = s["client"]
    admin = s["headers"](s["admin"])
    outsider = s["headers"](s["other"])
    with s["engine"].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {"id": s["other"]})
    club = c.post("/clubs", headers=admin, json={"name": "Asset Test Club"}).json()["id"]
    for uid in (s["member"], s["guest"]):
        assert c.post(f"/clubs/{club}/members", headers=admin,
                      json={"user_id": str(uid)}).status_code == 201
    payload = {"full_name": "New Member", "email": f"{uuid4()}@example.test",
               "password": "test-member-password", "role": "member"}
    assert c.post("/participants", headers=outsider, json=payload).status_code == 403
    created = c.post("/participants", headers=admin, json=payload)
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    s["extra_user_ids"].append(UUID(uid))
    for path in ("/participants", "/lofts", "/pigeons"):
        assert c.get(path, headers=outsider).status_code == 403
        listed = c.get(path, headers=admin)
        assert listed.status_code == 200, listed.text
        assert all("password_hash" not in row for row in listed.json())
    assert uid in [row["id"] for row in c.get("/participants", headers=admin).json()]
    edit_user = {"full_name": "Updated Member", "phone": "+639000000001"}
    assert c.put(f"/participants/{uid}", headers=outsider, json=edit_user).status_code == 403
    assert c.put(f"/participants/{uid}", headers=admin, json=edit_user).status_code == 200
    loft = c.post("/lofts", headers=admin, json={"user_id": uid, "name": "New Loft",
                  "latitude": 9.7, "longitude": 125.4})
    assert loft.status_code == 201, loft.text
    loft_id = loft.json()["id"]
    pigeon_payload = {"loft_id": loft_id, "official_ring_number": f"TEST-{uuid4()}"}
    assert c.post("/pigeons", headers=admin, json=pigeon_payload).status_code == 422
    assert c.post(f"/lofts/{loft_id}/verify", headers=outsider).status_code == 403
    assert c.post(f"/lofts/{loft_id}/verify", headers=admin).status_code == 200
    assert c.post("/pigeons", headers=outsider, json=pigeon_payload).status_code == 403
    pigeon = c.post("/pigeons", headers=admin, json=pigeon_payload)
    assert pigeon.status_code == 201, pigeon.text
    pid = pigeon.json()["id"]
    pigeon_edit = {"name": "Test Bird", "status": "active"}
    assert c.put(f"/pigeons/{pid}", headers=outsider, json=pigeon_edit).status_code == 403
    assert c.put(f"/pigeons/{pid}", headers=admin, json=pigeon_edit).status_code == 200
    loft_edit = {"name": "Moved Loft", "latitude": 9.6, "longitude": 125.4}
    assert c.put(f"/lofts/{loft_id}", headers=outsider, json=loft_edit).status_code == 403
    changed = c.put(f"/lofts/{loft_id}", headers=admin, json=loft_edit)
    assert changed.status_code == 200, changed.text
    assert changed.json()["verified"] is False
    assert c.post(f"/lofts/{loft_id}/verify", headers=admin).status_code == 200
    race = make_race(s)
    register(s, race, s["pigeon_guest"], "QR")
    busy_loft = {"name": "Busy Loft", "latitude": 9.5, "longitude": 125.5}
    assert c.put(f"/lofts/{s['loft_guest']}", headers=admin, json=busy_loft).status_code == 409
    assert c.put(f"/pigeons/{s['pigeon_guest']}", headers=admin,
                 json={"name": "Busy Bird", "status": "retired"}).status_code == 409
    assert c.post(f"/devices/{s['device']}/provision", headers=outsider).status_code == 403
    assert c.post(f"/devices/{s['device']}/provision", headers=admin).status_code == 200
    link = {"page_id": "test-page", "sender_psid": str(uuid4()), "user_id": str(s["guest"])}
    assert c.post("/clocking/messenger/links", headers=outsider, json=link).status_code == 403
    assert c.post("/clocking/messenger/links", headers=admin, json=link).status_code == 201
    issued = c.post("/clocking/qr/tokens", headers=admin, json={"entry_id":
        c.get(f"/races/{race}/entries", headers=admin).json()[0]["id"]})
    assert issued.status_code == 201
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("DELETE FROM club_memberships WHERE club_id=:club AND user_id=:user"),
                   {"club": club, "user": s["guest"]})
    scan = c.post("/clocking/qr/scans", headers=s["headers"](s["guest"]), json={
        "entry_id": issued.json()["entry_id"], "token": issued.json()["token"],
        "idempotency_key": str(uuid4())})
    assert scan.status_code == 403


def test_complete_club_guest_race_with_physical_review(scenario):
    """API workflow on disposable data; finalization deliberately fails closed."""
    s = scenario
    c = s["client"]
    admin = s["headers"](s["admin"])
    created = c.post("/clubs", headers=admin, json={"name": "Full Workflow Club"})
    assert created.status_code == 201, created.text
    club = created.json()["id"]
    birds = []
    for index in range(2):
        user = c.post("/participants", headers=admin, json={
            "club_id": club, "full_name": f"Workflow Guest {index}",
            "email": f"{uuid4()}@example.test", "password": "workflow-test-password",
            "role": "guest"})
        assert user.status_code == 201, user.text
        uid = UUID(user.json()["id"])
        s["extra_user_ids"].append(uid)
        loft = c.post("/lofts", headers=admin, json={"user_id": str(uid),
            "name": f"Workflow Loft {index}", "latitude": 9.8 - index * .1,
            "longitude": 125.5})
        assert loft.status_code == 201, loft.text
        loft_id = loft.json()["id"]
        ring = f"WORKFLOW-{uuid4()}"
        bird_payload = {"loft_id": loft_id, "official_ring_number": ring}
        assert c.post("/pigeons", headers=admin, json=bird_payload).status_code == 422
        assert c.post(f"/lofts/{loft_id}/verify", headers=admin).status_code == 200
        bird = c.post("/pigeons", headers=admin, json=bird_payload)
        assert bird.status_code == 201, bird.text
        birds.append((uid, bird.json()["id"], ring))
    race_response = c.post("/races", headers=admin, json={**schedule(),"club_id": club,
        "name": "Complete Guest Workflow", "release_latitude": 10,
        "release_longitude": 125.6, "minimum_speed_mpm": 0})
    assert race_response.status_code == 201, race_response.text
    race = race_response.json()["id"]
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    entries = [register(s, race, bird, "QR") for _, bird, _ in birds]
    tokens = []
    for entry in entries:
        issued = c.post("/clocking/qr/tokens", headers=admin, json={"entry_id": entry})
        assert issued.status_code == 201, issued.text
        tokens.append(issued.json()["token"])
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    # Only the disposable fixture is backdated to avoid an hour-long test.
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '1 hour' WHERE id=:id"),
                   {"id": race})
    events = []
    for (uid, _, _), entry, token in zip(birds, entries, tokens):
        arrival = c.post("/clocking/qr/scans", headers=s["headers"](uid), json={
            "entry_id": entry, "token": token, "idempotency_key": str(uuid4())})
        assert arrival.status_code == 202, arrival.text
        events.append(arrival.json()["event_id"])
    preview_url = f"/races/{race}/leaderboard-preview"
    assert c.get(preview_url, headers=admin).json()["entries"] == []
    for event in events:
        assert c.post(f"/clocking/events/{event}/review", headers=admin, json={
            "decision": "approve", "reason": "Workflow evidence reviewed"}).status_code == 200
    provisional = c.get(preview_url, headers=admin)
    assert provisional.status_code == 200, provisional.text
    rows = provisional.json()["entries"]
    assert len(rows) == 2
    assert [row["rank"] for row in rows] == [1, 2]
    assert rows[0]["speed_mpm"] > rows[1]["speed_mpm"]
    assert all(row["physical_verification"] == "not_recorded" for row in rows)
    for index, (event, (_, _, ring)) in enumerate(zip(events, birds)):
        result = c.post(f"/clocking/events/{event}/guest-verification", headers=admin, json={
            "decision": "confirmed" if index == 0 else "rejected",
            "ring_number_seen": ring, "evidence_note": "Physical inspection recorded by test official"})
        assert result.status_code == 201, result.text
    reviewed = c.get(preview_url, headers=admin).json()
    assert reviewed["official"] is False
    assert len(reviewed["entries"]) == 1
    row = reviewed["entries"][0]
    assert row["event_id"] == events[0]
    assert row["rank"] == 1
    assert row["physical_verification"] == "confirmed"
    assert row["physically_verified_at"] is not None
    assert row["verification_status"] == "provisional"
    assert row["speed_mpm"] == pytest.approx(row["distance_meters"] /
        (row["flight_duration_seconds"] / 60), abs=.00001)
    assert c.post(f"/races/{race}/close", headers=admin).status_code == 200
    assert c.post(f"/races/{race}/finalize", headers=admin).status_code == 409
    with s["engine"].connect() as db:
        assert db.execute(text("""SELECT count(*) FROM race_results rr JOIN race_entries e
            ON e.id=rr.entry_id WHERE e.race_id=:race"""), {"race": race}).scalar_one() == 0


def test_dashboard_administrator_api_workflow(scenario):
    """Exercise the dashboard's real requests without production credentials."""
    s = scenario
    c = s["client"]
    assert c.get("/dashboard/").status_code == 200
    login = c.post("/auth/login", json={"email": f"{s['admin']}@example.test",
                                        "password": "integration-password-123"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    profile = c.get("/auth/me", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["role"] == "chairman"
    assert c.get("/clubs", headers=headers).json() == []
    club = c.post("/clubs", headers=headers, json={"name": "Dashboard Club",
                                                  "description": "Dashboard workflow test"})
    assert club.status_code == 201, club.text
    club_id = club.json()["id"]
    assert c.get("/clubs", headers=headers).json()[0]["name"] == "Dashboard Club"
    created = c.post("/participants", headers=headers, json={"club_id": club_id,
        "full_name": "Dashboard Member", "email": f"{uuid4()}@example.test",
        "phone": None, "role": "member", "password": "dashboard-member-password"})
    assert created.status_code == 201, created.text
    uid = UUID(created.json()["id"])
    s["extra_user_ids"].append(uid)
    assert c.post(f"/clubs/{club_id}/members", headers=headers,
                  json={"user_id": str(s["guest"])}).status_code == 201
    directory = c.get(f"/participants?club_id={club_id}", headers=headers)
    assert directory.status_code == 200
    assert len(directory.json()) == 2
    assert {row["role_code"] for row in directory.json()} == {"member", "guest"}
    updated = c.put(f"/participants/{uid}", headers=headers,
                    json={"full_name": "Updated Dashboard Member", "phone": "+639123456789"})
    assert updated.status_code == 200
    person = next(row for row in c.get(f"/participants?club_id={club_id}", headers=headers).json()
                  if row["id"] == str(uid))
    assert person["phone"] == "+639123456789"
    changed = c.post("/auth/change-password", headers=headers, json={
        "current_password": "integration-password-123", "new_password": "dashboard-new-password"})
    assert changed.status_code == 200
    assert c.post("/auth/login", json={"email": f"{s['admin']}@example.test",
        "password": "integration-password-123"}).status_code == 401
    assert c.post("/auth/login", json={"email": f"{s['admin']}@example.test",
        "password": "dashboard-new-password"}).status_code == 200


def test_dynamic_reader_registration_and_provisional_arrival(scenario, tmp_path):
    s = scenario
    c = s['client']
    admin = s['headers'](s['admin'])
    outsider = s['headers'](s['other'])
    with s['engine'].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {'id': s['other']})
    club = c.post('/clubs', headers=admin, json={'name': 'Hardware Independent Club'}).json()['id']
    for uid in (s['member'], s['guest']):
        assert c.post(f'/clubs/{club}/members', headers=admin,
                      json={'user_id': str(uid)}).status_code == 201
    bird = c.post('/pigeons', headers=admin, json={'loft_id': str(s['loft_guest']),
                   'official_ring_number': f'TEST-{uuid4()}'})
    assert bird.status_code == 201
    pid = bird.json()['id']
    assert c.post(f'/pigeons/{pid}/rfid', headers=outsider, json={'uid': '00009999'}).status_code == 403
    assert c.post(f'/pigeons/{pid}/rfid', headers=admin, json={'uid': '00009999'}).status_code == 201
    assert c.post(f'/pigeons/{pid}/rfid', headers=admin, json={'uid': 'another'}).status_code == 409
    reader = {'loft_id': str(s['loft_guest']), 'device_identifier': f'USB-TEST-{uuid4()}',
              'reader_adapter': 'usb_hid', 'reader_protocol': 'ascii-newline-v1'}
    assert c.post('/devices', headers=outsider, json=reader).status_code == 403
    registered = c.post('/devices', headers=admin, json=reader)
    assert registered.status_code == 201, registered.text
    assert c.post('/devices', headers=admin, json=reader).status_code == 409
    did = registered.json()['id']
    assert c.get('/devices', headers=outsider).json() == []
    assert did in [row['id'] for row in c.get('/devices', headers=admin).json()]
    # The existing member RFID mapping provides an eligible race entry. Configure
    # that existing fixture reader as a simulator to test declared provenance.
    with s['engine'].begin() as db:
        db.execute(text("UPDATE devices SET reader_adapter='simulator',reader_protocol='test-text-v1' WHERE id=:id"),
                   {'id': s['device']})
    race = make_race(s)
    entry = register(s, race, s['pigeon_member'], 'RFID')
    assert c.post(f'/races/{race}/activate', headers=admin).status_code == 200
    credentials = c.post(f"/devices/{s['device']}/provision", headers=admin)
    token = credentials.json()['device_token']
    payload = {'message_id': str(uuid4()), 'race_id': race, 'ring_uid': f"RFID-{s['ring']}",
               'adapter_type': 'simulator', 'protocol': 'test-text-v1',
               'offline_buffered': True, 'device_recorded_at': '2026-01-01T00:00:00+00:00'}
    endpoint = f"/devices/{s['device']}/arrivals"
    headers = {'X-Device-Token': token}
    assert c.post(endpoint, headers=headers, json={**payload, 'adapter_type': 'serial'}).status_code == 422
    assert c.post(endpoint, headers=headers, json={**payload, 'device_recorded_at': '2026-01-01T00:00:00'}).status_code == 422
    first = c.post(endpoint, headers=headers, json=payload)
    assert first.status_code == 202, first.text
    repeated = c.post(endpoint, headers=headers, json=payload)
    assert repeated.status_code == 202
    assert repeated.json()['event_id'] == first.json()['event_id']
    assert repeated.json()['duplicate_request'] is True
    with s['engine'].connect() as db:
        evidence = db.execute(text('SELECT metadata,recorded_at FROM clocking_events WHERE id=:id'),
                              {'id': first.json()['event_id']}).mappings().one()
    assert evidence['metadata']['simulated'] is True
    assert evidence['metadata']['timestamp_trusted'] is False
    assert evidence['metadata']['adapter_type'] == 'simulator'
    assert evidence['metadata']['protocol'] == 'test-text-v1'
    assert evidence['recorded_at'] > datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Exercise the actual local queue and synchronizer against the real API/DB.
    # Lose the first acknowledgement after the server has committed, then retry.
    import httpx
    from pigeon_gateway.adapters import Reading
    from pigeon_gateway.config import Config
    from pigeon_gateway.queue import Queue
    from pigeon_gateway.sync import synchronize
    cfg = Config(backend_url='https://gateway.test', device_id=str(s['device']), race_id=race,
                 protocol='test-text-v1', queue_path=str(tmp_path / 'queue.sqlite3'))
    queue = Queue(cfg.queue_path)
    try:
        queue.enqueue(cfg, Reading(f"RFID-{s['ring']}", datetime.now(timezone.utc)))
        deliveries = []
        def bridge(request):
            response = c.post(request.url.path, content=request.content,
                              headers={'Content-Type': 'application/json', 'X-Device-Token': token})
            assert response.status_code == 202, response.text
            deliveries.append(response.json())
            if len(deliveries) == 1:
                raise httpx.ReadError('Acknowledgement lost after commit', request=request)
            return httpx.Response(response.status_code, json=response.json())
        with httpx.Client(transport=httpx.MockTransport(bridge)) as client:
            assert synchronize(queue, cfg, token, client, 100000000000)['retry'] == 1
            assert synchronize(queue, cfg, token, client, 100000000003)['sent'] == 1
        assert deliveries[0]['event_id'] == deliveries[1]['event_id']
        assert deliveries[1]['duplicate_request'] is True
        assert queue.counts() == {'sent': 1}
    finally:
        queue.close()


def test_live_race_first_eligible_arrival_and_review_policy(scenario):
    s = scenario
    c = s['client']
    admin = s['headers'](s['admin'])
    with s['engine'].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {'id': s['other']})
    race = make_race(s)
    member_entry = register(s, race, s['pigeon_member'], 'RFID')
    guest_entry = register(s, race, s['pigeon_guest'], 'QR')
    live_url = f'/races/{race}/live'
    assert c.get(live_url, headers=s['headers'](s['other'])).status_code == 403
    before = c.get(live_url, headers=admin)
    assert before.status_code == 200
    assert before.json()['registered_entries'] == 2
    assert before.json()['active_participants'] == 2
    assert before.json()['entries'] == []
    token = c.post('/clocking/qr/tokens', headers=admin, json={'entry_id': guest_entry}).json()['token']
    assert c.post(f'/races/{race}/activate', headers=admin).status_code == 200
    with s['engine'].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {'id': race})
    credentials = c.post(f"/devices/{s['device']}/provision", headers=admin)
    device_headers = {'X-Device-Token': credentials.json()['device_token']}
    endpoint = f"/devices/{s['device']}/arrivals"
    base = {'race_id': race, 'ring_uid': f"RFID-{s['ring']}", 'adapter_type': 'serial',
            'protocol': 'ascii-newline-v1', 'original_scan': f"RFID-{s['ring']}",
            'device_recorded_at': datetime.now(timezone.utc).isoformat(), 'offline_buffered': True}
    operator = c.post(endpoint, headers=device_headers, json={**base,
        'message_id': str(uuid4()), 'capture_mode': 'operator'})
    assert operator.status_code == 202
    assert c.get(live_url, headers=admin).json()['entries'] == []
    automatic_payload = {**base, 'message_id': str(uuid4()), 'capture_mode': 'automatic'}
    automatic = c.post(endpoint, headers=device_headers, json=automatic_payload)
    assert automatic.status_code == 202, automatic.text
    assert c.post(endpoint, headers=device_headers, json=automatic_payload).json()['duplicate_request'] is True
    assert c.post(endpoint, headers=device_headers, json={**automatic_payload,
        'original_scan': 'different-raw-value'}).status_code == 409
    later = c.post(endpoint, headers=device_headers, json={**automatic_payload, 'message_id': str(uuid4())})
    assert later.status_code == 202
    live = c.get(live_url, headers=admin).json()
    assert live['official'] is False
    assert live['arrived_entries'] == 1
    row = live['entries'][0]
    assert isinstance(row['loft_name'], str) and row['loft_name'].strip()
    assert row['loft_id'] is not None
    assert row['entry_id'] == member_entry
    assert row['event_id'] == automatic.json()['event_id']
    assert row['capture_mode'] == 'automatic'
    assert row['timestamp_policy'] == 'server_receipt'
    assert row['rank'] == row['arrival_order'] == 1
    assert row['speed_mpm'] == pytest.approx(row['distance_meters'] / (row['flight_duration_seconds'] / 60))
    assert row['reviewed'] is False
    guest = c.post('/clocking/qr/scans', headers=s['headers'](s['guest']), json={
        'entry_id': guest_entry, 'token': token, 'idempotency_key': str(uuid4())})
    assert guest.status_code == 202
    assert c.get(live_url, headers=admin).json()['arrived_entries'] == 1
    assert c.post(f"/clocking/events/{guest.json()['event_id']}/review", headers=admin,
                  json={'decision': 'approve', 'reason': 'Guest evidence reviewed'}).status_code == 200
    assert c.get(live_url, headers=admin).json()['arrived_entries'] == 2
    assert c.post(f"/clocking/events/{automatic.json()['event_id']}/review", headers=admin,
                  json={'decision': 'reject', 'reason': 'Reader evidence rejected'}).status_code == 200
    updated = c.get(live_url, headers=admin).json()
    member = next(row for row in updated['entries'] if row['entry_id'] == member_entry)
    assert member['event_id'] == later.json()['event_id']
    assert c.post(f"/clocking/events/{guest.json()['event_id']}/guest-verification", headers=admin,
        json={'decision': 'rejected', 'ring_number_seen': 'wrong-ring',
              'evidence_note': 'Physical inspection rejected this arrival'}).status_code == 201
    assert c.get(live_url, headers=admin).json()['arrived_entries'] == 1
    assert c.post(f'/races/{race}/close', headers=admin).status_code == 200
    assert c.post(f'/races/{race}/finalize', headers=admin).status_code == 409


def test_suspicious_clocking_validation_and_simulator_guards(scenario):
    from sqlalchemy.exc import DBAPIError
    s = scenario
    c = s['client']
    admin = s['headers'](s['admin'])
    created = c.post('/races', headers=admin, json={**schedule(),'name': 'Validation Race',
        'release_latitude': 10, 'release_longitude': 125.6, 'maximum_speed_mpm': 2000})
    assert created.status_code == 201
    race = created.json()['id']
    policy = {'maximum_speed_mpm': 3000, 'clock_tolerance_seconds': 5}
    assert c.put(f'/races/{race}/validation-policy', headers=admin, json=policy).status_code == 200
    assert c.post(f'/races/{race}/open', headers=admin).status_code == 200
    assert c.put(f'/races/{race}/validation-policy', headers=admin, json=policy).status_code == 409
    entry = register(s, race, s['pigeon_member'], 'RFID')
    assert c.post(f'/races/{race}/activate', headers=admin).status_code == 200
    with s['engine'].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {'id': race})
        db.execute(text('UPDATE race_entries SET distance_meters=30000 WHERE id=:id'), {'id': entry})
    payload = {'race_id': race, 'device_id': str(s['device']), 'rfid_uid': f"RFID-{s['ring']}",
               'idempotency_key': str(uuid4())}
    scan = c.post('/clocking/rfid/simulate', headers=admin, json=payload)
    assert scan.status_code == 202, scan.text
    fast_id = scan.json()['event_id']
    # Disposable fixture only: represent a one-second flight over 30 km.
    with s['engine'].begin() as db:
        db.execute(text('''UPDATE clocking_events SET recorded_at=r.actual_release_at+interval '1 second',
            received_at=r.actual_release_at+interval '1 second' FROM races r
            WHERE clocking_events.id=:event AND r.id=:race'''), {'event': fast_id, 'race': race})
    validation_url = f'/races/{race}/validation'
    assert c.get(validation_url, headers=s['headers'](s['guest'])).status_code == 403
    flags = c.get(validation_url, headers=admin).json()
    assert flags['suspicious_events'] == 1
    assert 'speed_above_maximum' in flags['flagged_events'][0]['blocking_flags']
    assert c.get(f'/races/{race}/live', headers=admin).json()['entries'] == []
    assert c.post(f'/clocking/events/{fast_id}/review', headers=admin,
                  json={'decision': 'approve', 'reason': 'Approval cannot bypass validation'}).status_code == 200
    assert c.get(f'/races/{race}/leaderboard-preview', headers=admin).json()['entries'] == []
    repeated = c.post('/clocking/rfid/simulate', headers=admin, json=payload)
    assert repeated.json()['event_id'] == fast_id
    assert c.get(validation_url, headers=admin).json()['simulated_events'] == 1
    later = c.post('/clocking/rfid/simulate', headers=admin,
                   json={**payload, 'idempotency_key': str(uuid4())})
    assert later.status_code == 202
    valid_id = later.json()['event_id']
    live = c.get(f'/races/{race}/live', headers=admin).json()
    assert live['entries'][0]['event_id'] == valid_id
    assert live['entries'][0]['rank'] == 1
    assert live['repeat_scans'] == 1
    assert live['suspicious_events'] == 1
    assert live['entries'][0]['capture_mode'] == 'simulated'
    with pytest.raises(DBAPIError, match='Simulated'):
        with s['engine'].begin() as db:
            db.execute(text("UPDATE clocking_events SET status='valid' WHERE id=:id"), {'id': valid_id})
    with s['engine'].begin() as db:
        db.execute(text("UPDATE clocking_events SET metadata='{}'::jsonb WHERE id=:id"), {'id': valid_id})
        assert db.execute(text("SELECT metadata->>'simulated' FROM clocking_events WHERE id=:id"),
                          {'id': valid_id}).scalar_one() == 'true'
    with pytest.raises(DBAPIError, match='Simulated or suspicious'):
        with s['engine'].begin() as db:
            db.execute(text('''INSERT INTO race_results(entry_id,accepted_event_id,arrival_at,
                flight_duration_seconds,distance_meters,speed_mpm,qualifying_status,verification_status)
                VALUES (:entry,:event,now(),1800,30000,1000,'qualified','approved')'''),
                {'entry': entry, 'event': valid_id})
    for observed, expected in [('not-a-date', 'invalid_observed_timestamp'),
            ('2020-01-01T00:00:00Z', 'observation_not_after_release'),
            ((datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), 'observation_in_future')]:
        with s['engine'].begin() as db:
            db.execute(text("UPDATE clocking_events SET metadata=jsonb_set(metadata,'{device_recorded_at}',to_jsonb(CAST(:observed AS text))) WHERE id=:id"),
                       {'id': valid_id, 'observed': observed})
        flagged = c.get(validation_url, headers=admin).json()['flagged_events']
        assert expected in next(row for row in flagged if row['event_id'] == valid_id)['blocking_flags']
        assert c.get(f'/races/{race}/live', headers=admin).json()['entries'] == []
    # Exact maximum speed is permitted, and a timestamp equal to release is not.
    with s['engine'].begin() as db:
        db.execute(text('''UPDATE clocking_events SET metadata=jsonb_build_object('simulated',true),
            recorded_at=r.actual_release_at+interval '10 minutes',received_at=r.actual_release_at+interval '10 minutes'
            FROM races r WHERE clocking_events.id=:event AND r.id=:race'''), {'event': valid_id, 'race': race})
    assert c.get(f'/races/{race}/live', headers=admin).json()['entries'][0]['speed_mpm'] == 3000
    with s['engine'].begin() as db:
        db.execute(text('''UPDATE clocking_events SET recorded_at=r.actual_release_at,received_at=r.actual_release_at
            FROM races r WHERE clocking_events.id=:event AND r.id=:race'''), {'event': valid_id, 'race': race})
    flagged = c.get(validation_url, headers=admin).json()['flagged_events']
    assert 'arrival_not_after_release' in next(row for row in flagged if row['event_id'] == valid_id)['blocking_flags']


def test_member_gps_loft_verification_and_distance_snapshot(scenario):
    from app.calculations import distance_meters
    s = scenario
    c = s['client']
    admin = s['headers'](s['admin'])
    with s['engine'].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {'id': s['other']})
    outsider = s['headers'](s['other'])
    club = c.post('/clubs', headers=admin, json={'name': 'GPS Test Club'}).json()['id']
    user = c.post('/participants', headers=admin, json={'full_name': 'GPS Test Guest',
        'email': f'{uuid4()}@example.test', 'password': 'gps-test-guest-password', 'role': 'guest'})
    assert user.status_code == 201
    uid = user.json()['id']
    s['extra_user_ids'].append(UUID(uid))
    town = {'user_id': uid, 'name': 'Sison reference example', 'address': 'Sison, Surigao del Norte', 'latitude': 9.6588,
            'longitude': 125.5286, 'coordinate_source': 'town_reference'}
    assert c.post('/lofts', headers=outsider, json=town).status_code == 403
    saved = c.post('/lofts', headers=admin, json=town)
    assert saved.status_code == 201, saved.text
    loft = saved.json()['id']
    assert c.post(f'/lofts/{loft}/verify', headers=admin).status_code == 422
    gps = {'name': 'Verified test loft', 'latitude': 9.65881, 'longitude': 125.52861,
           'coordinate_source': 'browser_gps', 'gps_accuracy_m': 8.5,
           'gps_captured_at': datetime.now(timezone.utc).isoformat()}
    assert c.put(f'/lofts/{loft}', headers=outsider, json=gps).status_code == 403
    assert c.put(f'/lofts/{loft}', headers=admin,
                 json={**gps, 'gps_accuracy_m': None}).status_code == 422
    changed = c.put(f'/lofts/{loft}', headers=admin, json=gps)
    assert changed.status_code == 200, changed.text
    assert changed.json()['verified'] is False
    assert c.post(f'/lofts/{loft}/verify', headers=admin).status_code == 200
    record = next(row for row in c.get(f'/lofts?club_id={club}', headers=admin).json() if row['id'] == loft)
    assert record['gps_accuracy_m'] == 8.5
    assert record['gps_captured_at'] is not None
    assert record['coordinate_source'] == 'browser_gps'
    assert record['address'] == 'Sison, Surigao del Norte'  # Older clients preserve the omitted field.
    # Refreshing the location evidence clears verification even at the same point.
    gps['gps_accuracy_m'] = 6
    assert c.put(f'/lofts/{loft}', headers=admin, json=gps).json()['verified'] is False
    assert c.post(f'/lofts/{loft}/verify', headers=admin).status_code == 200
    bird = c.post('/pigeons', headers=admin, json={'loft_id': loft, 'official_ring_number': f'GPS-{uuid4()}'})
    assert bird.status_code == 201
    race = make_race(s)
    entry = register(s, race, bird.json()['id'], 'QR')
    expected = distance_meters(10, 125.6, gps['latitude'], gps['longitude'])
    listed = c.get(f'/races/{race}/entries', headers=admin).json()[0]
    assert listed['distance_meters'] == pytest.approx(expected, abs=.001)
    assert c.put(f'/lofts/{loft}', headers=admin, json={**gps, 'latitude': 9.7}).status_code == 409
    with s['engine'].connect() as db:
        snapshot = db.execute(text('SELECT loft_latitude,loft_longitude,distance_meters FROM race_entries WHERE id=:id'),
                              {'id': entry}).mappings().one()
    assert float(snapshot['loft_latitude']) == gps['latitude']
    assert float(snapshot['distance_meters']) == pytest.approx(expected, abs=.001)
    address_edit = c.put(f'/lofts/{loft}', headers=admin,
                         json={**gps, 'address': 'Test barangay, Sison, Surigao del Norte'})
    assert address_edit.status_code == 200, address_edit.text
    assert address_edit.json()['address'] == 'Test barangay, Sison, Surigao del Norte'
    assert address_edit.json()['verified'] is True  # Text correction does not change racing coordinates.


def make_race(s):
    c=s["client"]
    headers=s["headers"](s["admin"])
    race=c.post("/races",headers=headers,json={**schedule(),**schedule(),
        "name":"Postgres Integration Race","release_latitude":10.0,
        "release_longitude":125.6})
    assert race.status_code==201, race.text
    race_id=race.json()["id"]
    opened=c.post(f"/races/{race_id}/open",headers=headers)
    assert opened.status_code==200, opened.text
    return race_id

def register(s,race_id,pigeon,method):
    r=s["client"].post(f"/races/{race_id}/entries",
        headers=s["headers"](s["admin"]),
        json={"pigeon_id":str(pigeon),"expected_method":method})
    assert r.status_code==201,r.text
    return r.json()["id"]

def test_race_registration_and_duplicate(scenario):
    s=scenario
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    again=s["client"].post(f"/races/{race}/entries",
        headers=s["headers"](s["admin"]),
        json={"pigeon_id":str(s["pigeon_guest"]),"expected_method":"QR"})
    assert again.status_code==409
    listed=s["client"].get(f"/races/{race}/entries",headers=s["headers"](s["admin"]))
    assert listed.status_code==200
    assert any(row["id"]==entry for row in listed.json())

def test_qr_ownership_replay_revocation_and_review(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    token1=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert token1.status_code==201,token1.text
    token2=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert token2.status_code==201,token2.text
    activated=c.post(f"/races/{race}/activate",headers=admin)
    assert activated.status_code==200,activated.text
    key=str(uuid4())
    payload={"entry_id":entry,"token":token2.json()["token"],"idempotency_key":key}
    stolen=c.post("/clocking/qr/scans",headers=s["headers"](s["other"]),json=payload)
    assert stolen.status_code==403
    expired=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),
        json={**payload,"token":token1.json()["token"]})
    assert expired.status_code==401
    first=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),json=payload)
    assert first.status_code==202,first.text
    second=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),json=payload)
    assert second.status_code==202,second.text
    assert second.json()["event_id"]==first.json()["event_id"]
    assert second.json()["duplicate_request"] is True
    review=c.post(f"/clocking/events/{first.json()['event_id']}/review",
        headers=admin,json={"decision":"reject","reason":"Unverifiable guest submission"})
    assert review.status_code==200,review.text
    assert review.json()["event_status"]=="invalid"
    replay_after_rejection=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),json=payload)
    assert replay_after_rejection.status_code==202,replay_after_rejection.text
    assert replay_after_rejection.json()["status"]=="invalid"
    repeated=c.post(f"/clocking/events/{first.json()['event_id']}/review",
        headers=admin,json={"decision":"approve","reason":"Second review attempt"})
    assert repeated.status_code==409


@pytest.mark.parametrize('source', ['usb_qr', 'web_camera'])
def test_qr_scanner_provenance_and_owned_entry_listing(scenario, source):
    import json
    s = scenario
    c = s['client']
    admin = s['headers'](s['admin'])
    guest = s['headers'](s['guest'])
    race = make_race(s)
    entry = register(s, race, s['pigeon_guest'], 'QR')
    issued = c.post('/clocking/qr/tokens', headers=admin, json={'entry_id': entry})
    assert issued.status_code == 201, issued.text
    qr = json.loads(issued.json()['qr_payload'])
    assert qr == {'version': 1, 'entry_id': str(entry), 'token': issued.json()['token']}
    assert c.post(f'/races/{race}/activate', headers=admin).status_code == 200
    own = c.get('/clocking/qr/entries', headers=guest)
    assert own.status_code == 200, own.text
    assert str(entry) in {row['entry_id'] for row in own.json()}
    other = c.get('/clocking/qr/entries', headers=s['headers'](s['other']))
    assert str(entry) not in {row['entry_id'] for row in other.json()}
    payload = {'entry_id': str(entry), 'token': qr['token'], 'idempotency_key': str(uuid4()), 'capture_source': source}
    received = c.post('/clocking/qr/scans', headers=guest, json=payload)
    assert received.status_code == 202, received.text
    assert received.json()['official_result_created'] is False
    replay = c.post('/clocking/qr/scans', headers=guest, json=payload)
    assert replay.json()['event_id'] == received.json()['event_id']
    changed_source = c.post('/clocking/qr/scans', headers=guest,
                            json={**payload, 'capture_source': 'manual'})
    assert changed_source.status_code == 409
    rotated = c.post('/clocking/qr/tokens', headers=admin, json={'entry_id': entry})
    assert rotated.status_code == 201
    changed_token = c.post('/clocking/qr/scans', headers=guest,
                           json={**payload, 'token': rotated.json()['token']})
    assert changed_token.status_code == 409
    with s['engine'].begin() as db:
        db.execute(text("UPDATE qr_tokens SET expires_at=now()-interval '1 second' WHERE id=:id"),
                   {'id': rotated.json()['token_id']})
    expired = c.post('/clocking/qr/scans', headers=guest, json={**payload,
        'token': rotated.json()['token'], 'idempotency_key': str(uuid4())})
    assert expired.status_code == 401
    with s['engine'].connect() as db:
        row = db.execute(text('SELECT status,metadata FROM clocking_events WHERE id=:id'),
                         {'id': received.json()['event_id']}).mappings().one()
        assert row['status'] == 'pending'
        assert row['metadata']['capture_source'] == source
        assert row['metadata']['capture_mode'] == 'operator'
        assert row['metadata']['timestamp_trusted'] is False
        assert qr['token'] not in json.dumps(row['metadata'])

def test_rfid_simulator_idempotency_and_wrong_device(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    register(s,race,s["pigeon_member"],"RFID")
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    key=str(uuid4())
    payload={"race_id":race,"device_id":str(s["device"]),
             "rfid_uid":f"RFID-{s['ring']}","idempotency_key":key}
    invalid=c.post("/clocking/rfid/simulate",headers=admin,
                   json={**payload,"device_id":str(uuid4())})
    assert invalid.status_code==404
    first=c.post("/clocking/rfid/simulate",headers=admin,json=payload)
    assert first.status_code==202,first.text
    repeated=c.post("/clocking/rfid/simulate",headers=admin,json=payload)
    assert repeated.status_code==202,repeated.text
    assert repeated.json()["event_id"]==first.json()["event_id"]
    events=c.get("/clocking/events",headers=admin,params={"race_id":race})
    assert events.status_code==200
    assert len(events.json())==1


def test_approved_guest_arrival_appears_in_provisional_leaderboard(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    issued=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert issued.status_code==201,issued.text
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {"id":race})
    arrival=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),json={
        "entry_id":entry,"token":issued.json()["token"],"idempotency_key":str(uuid4())
    })
    assert arrival.status_code==202,arrival.text
    before=c.get(f"/races/{race}/leaderboard-preview",headers=admin)
    assert before.status_code==200,before.text
    assert before.json()["entries"]==[]
    reviewed=c.post(f"/clocking/events/{arrival.json()['event_id']}/review",
        headers=admin,json={"decision":"approve","reason":"Verified supporting arrival evidence"})
    assert reviewed.status_code==200,reviewed.text
    preview=c.get(f"/races/{race}/leaderboard-preview",headers=admin)
    assert preview.status_code==200,preview.text
    assert preview.json()["official"] is False
    assert len(preview.json()["entries"])==1
    assert preview.json()["entries"][0]["entry_id"]==entry
    assert preview.json()["entries"][0]["clocking_method"]=="QR"
    assert preview.json()["entries"][0]["verification_status"]=="provisional"


def test_close_and_finalization_fail_closed(scenario):
    s=scenario
    client=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    # No race may be finalized while registration remains open.
    premature=client.post(f"/races/{race}/finalize",headers=admin)
    assert premature.status_code==409
    assert client.post(f"/races/{race}/activate",headers=admin).status_code==200
    closed=client.post(f"/races/{race}/close",headers=admin)
    assert closed.status_code==200,closed.text
    assert closed.json()["official"] is False
    assert client.post(f"/races/{race}/close",headers=admin).status_code==409
    readiness=client.get(f"/races/{race}/finalization-readiness",headers=admin)
    assert readiness.status_code==200,readiness.text
    report=readiness.json()
    assert report["race_status"]=="closed"
    assert report["ready"] is False and report["official"] is False
    assert report["evidence_summary_official"] is False
    assert report["evidence_summary"]["registered_entries"]==0
    assert report["evidence_summary"]["submitted_events"]==0
    assert report["evidence_summary"]["approved_events"]==0
    assert report["evidence_summary"]["guest_physically_confirmed"]==0
    assert report["evidence_summary"]["simulated_events"]==0
    assert report["evidence_summary"]["untrusted_rfid_timestamps"]==0
    assert report["evidence_summary"]["qr_events_without_confirmation"]==0
    assert report["evidence_summary"]["rfid_events_without_certified_provenance"]==0
    assert report["evidence_summary"]["rfid_events_with_device_time_claims"]==0
    assert report["evidence_diagnostics"]=={
        "simulated_arrivals_present":False,
        "untrusted_rfid_timestamps_present":False,
        "qr_without_physical_confirmation_present":False,
        "validation_blockers_present":False,
        "rfid_without_certified_provenance_present":False,
        "rfid_device_time_claims_present":False,
    }
    assert client.get(f"/races/{race}/finalization-readiness").status_code==401
    blocked=client.post(f"/races/{race}/finalize",headers=admin)
    assert blocked.status_code==409
    assert "disabled" in blocked.json()["detail"]
    with s["engine"].connect() as db:
        assert db.execute(text("SELECT status FROM races WHERE id=:id"),
                          {"id":race}).scalar_one()=="closed"
        assert db.execute(text("SELECT count(*) FROM race_results")).scalar_one()==0


def test_official_guest_verification_requires_matching_ring_and_is_one_time(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    issued=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert issued.status_code==201,issued.text
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    scan=c.post("/clocking/qr/scans",headers=s["headers"](s["guest"]),json={
        "entry_id":entry,"token":issued.json()["token"],"idempotency_key":str(uuid4())
    })
    assert scan.status_code==202,scan.text
    url=f"/clocking/events/{scan.json()['event_id']}/guest-verification"
    payload={"decision":"confirmed","ring_number_seen":"WRONG",
             "evidence_note":"Observed pigeon and ring in person at loft"}
    assert c.post(url,headers=s["headers"](s["guest"]),json=payload).status_code==403
    assert c.post(url,headers=admin,json=payload).status_code==422
    payload["ring_number_seen"]=f"TEST-{s['pigeon_guest']}"
    verified=c.post(url,headers=admin,json=payload)
    assert verified.status_code==201,verified.text
    assert verified.json()["ring_matched"] is True
    assert verified.json()["official_result_created"] is False
    assert c.post(url,headers=admin,json=payload).status_code==409
    assert c.post(f"/races/{race}/close",headers=admin).status_code==200
    assert c.post(f"/races/{race}/finalize",headers=admin).status_code==409


def test_esp32_gateway_auth_replay_and_untrusted_offline_clock(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    register(s,race,s["pigeon_member"],"RFID")
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    endpoint=f"/devices/{s['device']}/arrivals"
    payload={"message_id":str(uuid4()),"race_id":race,
             "ring_uid":f"RFID-{s['ring']}","offline_buffered":True,
             "device_recorded_at":"2026-01-01T00:00:00Z"}
    assert c.post(endpoint,json=payload).status_code==401
    provision=c.post(f"/devices/{s['device']}/provision",headers=admin)
    assert provision.status_code==200,provision.text
    token=provision.json()["device_token"]
    assert c.post(endpoint,headers={"X-Device-Token":"invalid"},json=payload).status_code==401
    first=c.post(endpoint,headers={"X-Device-Token":token},json=payload)
    assert first.status_code==202,first.text
    assert first.json()["official_result_created"] is False
    again=c.post(endpoint,headers={"X-Device-Token":token},json=payload)
    assert again.status_code==202,again.text
    assert again.json()["duplicate_request"] is True
    assert again.json()["event_id"]==first.json()["event_id"]
    assert c.post(endpoint,headers={"X-Device-Token":token},
                  json={**payload,"ring_uid":"different"}).status_code==409
    with s["engine"].connect() as db:
        row=db.execute(text("SELECT recorded_at,metadata FROM clocking_events WHERE id=:id"),
                       {"id":first.json()["event_id"]}).mappings().one()
        assert row["recorded_at"].year != 2026 or row["recorded_at"].month != 1
        assert row["metadata"]["timestamp_trusted"] is False
    rotated=c.post(f"/devices/{s['device']}/provision",headers=admin)
    assert rotated.status_code==200
    assert c.post(endpoint,headers={"X-Device-Token":token},
                  json={**payload,"message_id":str(uuid4())}).status_code==401


def test_web_mobile_arrival_provenance_and_replay(scenario):
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    issued=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert issued.status_code==201,issued.text
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    payload={"entry_id":entry,"token":issued.json()["token"],
             "idempotency_key":str(uuid4()),"channel":"web"}
    url="/clocking/manual/arrivals"
    assert c.post(url,json=payload).status_code==401
    assert c.post(url,headers=s["headers"](s["other"]),json=payload).status_code==403
    first=c.post(url,headers=s["headers"](s["guest"]),json=payload)
    assert first.status_code==202,first.text
    assert first.json()["official_result_created"] is False
    repeated=c.post(url,headers=s["headers"](s["guest"]),json=payload)
    assert repeated.status_code==202,repeated.text
    assert repeated.json()["duplicate_request"] is True
    assert repeated.json()["event_id"]==first.json()["event_id"]
    changed=c.post(url,headers=s["headers"](s["guest"]),json={**payload,"channel":"mobile"})
    assert changed.status_code==409,changed.text
    source=c.get(f"/clocking/events/{first.json()['event_id']}/source",headers=admin)
    assert source.status_code==200,source.text
    assert source.json()["channel"]=="web"
    assert source.json()["clock_integrity_verified"] is False
    assert c.get(f"/clocking/events/{first.json()['event_id']}/source",
                 headers=s["headers"](s["guest"])).status_code==403


def test_signed_sms_webhook_auth_sender_replay_and_provenance(scenario, monkeypatch):
    import hashlib
    import hmac
    import json
    s=scenario
    c=s["client"]
    admin=s["headers"](s["admin"])
    race=make_race(s)
    entry=register(s,race,s["pigeon_guest"],"QR")
    issued=c.post("/clocking/qr/tokens",headers=admin,json={"entry_id":entry})
    assert issued.status_code==201,issued.text
    assert c.post(f"/races/{race}/activate",headers=admin).status_code==200
    sender="+639171234567"
    with s["engine"].begin() as db:
        db.execute(text("UPDATE users SET phone=:phone WHERE id=:id"),
                   {"phone":sender,"id":s["guest"]})
    secret="sms-integration-test-secret-"+"x"*48
    monkeypatch.setenv("SMS_WEBHOOK_SECRET",secret)
    payload={"provider":"testgateway","message_id":str(uuid4()),
             "sender":sender,"entry_id":entry,"token":issued.json()["token"]}
    raw=json.dumps(payload,separators=(",",":")).encode()
    sig=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    url="/clocking/sms/webhook"
    assert c.post(url,content=raw,headers={"Content-Type":"application/json"}).status_code==401
    assert c.post(url,content=raw,headers={"X-Dove-SMS-Signature":"bad"}).status_code==401
    first=c.post(url,content=raw,headers={"X-Dove-SMS-Signature":sig,
                                          "Content-Type":"application/json"})
    assert first.status_code==202,first.text
    assert first.json()["official_result_created"] is False
    repeated=c.post(url,content=raw,headers={"X-Dove-SMS-Signature":sig})
    assert repeated.status_code==202,repeated.text
    assert repeated.json()["duplicate_request"] is True
    assert repeated.json()["event_id"]==first.json()["event_id"]
    source=c.get(f"/clocking/events/{first.json()['event_id']}/source",headers=admin)
    assert source.status_code==200,source.text
    assert source.json()["channel"]=="sms"
    assert source.json()["clock_integrity_verified"] is False
    wrong={**payload,"sender":"+639170000000","message_id":str(uuid4())}
    wrong_raw=json.dumps(wrong).encode()
    wrong_sig=hmac.new(secret.encode(),wrong_raw,hashlib.sha256).hexdigest()
    denied=c.post(url,content=wrong_raw,headers={"X-Dove-SMS-Signature":wrong_sig})
    assert denied.status_code==403,denied.text


def test_messenger_verification_and_unsigned_rejection(scenario, monkeypatch):
    s=scenario
    c=s["client"]
    monkeypatch.setenv("META_VERIFY_TOKEN","verification-test-value-"+"x"*40)
    monkeypatch.setenv("META_APP_SECRET","application-test-value-"+"x"*40)
    monkeypatch.setenv("META_PAGE_ID","test-page")
    url="/clocking/messenger/webhook"
    assert c.get(url,params={"hub.mode":"subscribe","hub.verify_token":"incorrect",
                             "hub.challenge":"challenge"}).status_code==403
    valid=c.get(url,params={"hub.mode":"subscribe",
        "hub.verify_token":"verification-test-value-"+"x"*40,
        "hub.challenge":"challenge"})
    assert valid.status_code==200
    assert valid.text=="challenge"
    assert c.post(url,json={"object":"page","entry":[]}).status_code==401


def test_messenger_signed_arrival_replay_and_provenance(scenario, monkeypatch):
    import hashlib
    import hmac
    import json
    s = scenario
    client = s["client"]
    admin = s["headers"](s["admin"])
    monkeypatch.setenv("META_APP_SECRET", "integration-secret-" + "x" * 40)
    monkeypatch.setenv("META_PAGE_ID", "test-page")
    race = make_race(s)
    entry = register(s, race, s["pigeon_guest"], "QR")
    token_response = client.post("/clocking/qr/tokens", headers=admin,
                                 json={"entry_id": entry})
    assert token_response.status_code == 201
    assert client.post(f"/races/{race}/activate", headers=admin).status_code == 200
    link = client.post("/clocking/messenger/links", headers=admin,
                       json={"page_id": "test-page", "sender_psid": "test-psid",
                             "user_id": str(s["guest"])})
    assert link.status_code == 201, link.text
    message = {"object": "page", "entry": [{"id": "test-page", "messaging": [{
        "sender": {"id": "test-psid"},
        "message": {"mid": str(uuid4()),
                    "text": "CLOCK " + str(entry) + " " + token_response.json()["token"]}
    }]}]}
    raw = json.dumps(message).encode()
    signature = "sha256=" + hmac.new(
        ("integration-secret-" + "x" * 40).encode(), raw, hashlib.sha256
    ).hexdigest()
    headers = {"X-Hub-Signature-256": signature}
    first = client.post("/clocking/messenger/webhook", content=raw, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["processed"] == 1
    second = client.post("/clocking/messenger/webhook", content=raw, headers=headers)
    assert second.status_code == 200, second.text
    with s["engine"].connect() as db:
        sources = db.execute(text("""
            SELECT src.channel, src.clock_integrity_verified
            FROM clocking_event_sources src
            JOIN clocking_events ev ON ev.id = src.event_id
            WHERE ev.entry_id = :entry
        """), {"entry": entry}).mappings().all()
    assert len(sources) == 1
    assert sources[0]["channel"] == "messenger"
    assert sources[0]["clock_integrity_verified"] is False


def test_messenger_rejects_unlinked_sender_and_wrong_page(scenario, monkeypatch):
    import hashlib
    import hmac
    import json
    s = scenario
    client = s["client"]
    monkeypatch.setenv("META_APP_SECRET", "integration-secret-" + "y" * 40)
    monkeypatch.setenv("META_PAGE_ID", "allowed-page")
    race = make_race(s)
    entry = register(s, race, s["pigeon_guest"], "QR")
    issued = client.post("/clocking/qr/tokens",
                         headers=s["headers"](s["admin"]), json={"entry_id": entry})
    assert issued.status_code == 201
    assert client.post(f"/races/{race}/activate",
                       headers=s["headers"](s["admin"])).status_code == 200
    for page in ("allowed-page", "wrong-page"):
        message = {"object": "page", "entry": [{"id": page, "messaging": [{
            "sender": {"id": "unlinked-psid"},
            "message": {"mid": str(uuid4()),
                        "text": "CLOCK " + str(entry) + " " + issued.json()["token"]}
        }]}]}
        raw = json.dumps(message).encode()
        signature = "sha256=" + hmac.new(
            ("integration-secret-" + "y" * 40).encode(), raw, hashlib.sha256
        ).hexdigest()
        response = client.post("/clocking/messenger/webhook", content=raw,
                               headers={"X-Hub-Signature-256": signature})
        assert response.status_code == 200, response.text
        assert response.json()["processed"] == 0
    with s["engine"].connect() as db:
        count = db.execute(text("""
            SELECT count(*) FROM clocking_events WHERE entry_id = :entry
        """), {"entry": entry}).scalar_one()
    assert count == 0


def test_messenger_reused_message_id_does_not_abort_batch(scenario, monkeypatch):
    import hashlib
    import hmac
    import json
    s = scenario
    client = s["client"]
    admin = s["headers"](s["admin"])
    secret = "integration-secret-" + "z" * 40
    monkeypatch.setenv("META_APP_SECRET", secret)
    monkeypatch.setenv("META_PAGE_ID", "batch-page")
    race = make_race(s)
    entry = register(s, race, s["pigeon_guest"], "QR")
    token = client.post("/clocking/qr/tokens", headers=admin,
                        json={"entry_id": entry}).json()["token"]
    assert client.post(f"/races/{race}/activate", headers=admin).status_code == 200
    assert client.post("/clocking/messenger/links", headers=admin, json={
        "page_id": "batch-page", "sender_psid": "batch-psid",
        "user_id": str(s["guest"])}).status_code == 201

    def deliver(*events):
        body = json.dumps({"object": "page", "entry": [{"id": "batch-page", "messaging": [
            {"sender": {"id": "batch-psid"}, "message": {"mid": mid, "text": text}}
            for mid, text in events]}]}).encode()
        signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return client.post("/clocking/messenger/webhook", content=body,
                           headers={"X-Hub-Signature-256": signature})

    command = f"CLOCK {entry} {token}"
    reused = str(uuid4())
    assert deliver((reused, command)).json()["processed"] == 1
    # Same message ID, altered content, followed by a valid new message in one batch.
    response = deliver((reused, command + "x"), (str(uuid4()), command))
    assert response.status_code == 200, response.text
    assert response.json()["processed"] == 1
    assert response.json()["ignored"] == 1
    with s["engine"].connect() as db:
        assert db.execute(text("SELECT count(*) FROM clocking_events WHERE entry_id=:e"),
                          {"e": entry}).scalar_one() == 2
