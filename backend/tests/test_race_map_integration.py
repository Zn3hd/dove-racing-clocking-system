"""Race map, podium, loft profile and loft photo integration checks."""
import io
import json
import os
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import text

from test_postgres_e2e import scenario, register, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def club_race(s):
    """Club race with the member's RFID pigeon and a guest's QR pigeon, released 30 min ago."""
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "Map test club"}).json()["id"]
    for user in ("member", "guest"):
        added = c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])})
        assert added.status_code == 201, added.text
    race = c.post("/races", headers=admin, json={**schedule(),
        "club_id": club, "name": "Map race", "release_latitude": 10.0, "release_longitude": 125.6})
    assert race.status_code == 201, race.text
    race = race.json()["id"]
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    member_entry = register(s, race, s["pigeon_member"], "RFID")
    register(s, race, s["pigeon_guest"], "QR")
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"),
                   {"id": race})
        db.execute(text("UPDATE race_entries SET distance_meters=30000 WHERE id=:id"), {"id": member_entry})
        # A real (non-simulated) automatic reader arrival: 30 km in 30 min = 1000 m/min.
        db.execute(text("""INSERT INTO clocking_events(id,entry_id,method,device_id,idempotency_key,
                recorded_at,status,metadata)
            VALUES (:id,:entry,'RFID',:device,:key,now(),'pending',CAST(:meta AS jsonb))"""),
            {"id": uuid4(), "entry": member_entry, "device": s["device"], "key": str(uuid4()),
             "meta": json.dumps({"capture_mode": "automatic", "timestamp_trusted": False})})
    return club, race, member_entry


def test_race_map_shows_lofts_and_podium_to_club_admins_and_members(scenario):
    s = scenario
    c = s["client"]
    club, race, _ = club_race(s)
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))

    assert c.get(f"/races/{race}/map").status_code == 401
    assert c.get(f"/races/{race}/map", headers=guest).status_code == 403

    view = c.get(f"/races/{race}/map", headers=admin)
    assert view.status_code == 200, view.text
    data = view.json()
    assert data["race"]["release_latitude"] == 10.0 and data["official"] is False
    lofts = {loft["loft_id"]: loft for loft in data["lofts"]}
    assert set(lofts) == {str(s["loft_member"]), str(s["loft_guest"])}
    mine = lofts[str(s["loft_member"])]
    assert (mine["latitude"], mine["longitude"]) == (9.8, 125.5)
    assert mine["arrived"] == 1 and mine["best_rank"] == 1 and mine["verified"] is True
    assert lofts[str(s["loft_guest"])]["arrived"] == 0
    leader = data["podium"]["leader"]
    assert leader["official_ring_number"] == f"TEST-{s['pigeon_member']}"
    assert round(leader["speed_mpm"]) == 1000
    assert data["podium"]["leader_label"] == "Leading now"
    assert [row["rank"] for row in data["podium"]["boards"]["member"]] == [1]

    member_view = c.get(f"/races/{race}/map", headers=member)
    assert member_view.status_code == 200, member_view.text
    assert member_view.json()["includes_simulated"] is False
    assert len(member_view.json()["lofts"]) == 2  # Members see every loft in the race.

    with s["engine"].begin() as db:  # The scheduled end passes.
        db.execute(text("""UPDATE races SET scheduled_release_at=now()-interval '2 hours',
            scheduled_end_at=now()-interval '1 second' WHERE id=:id"""), {"id": race})
    closed = c.get(f"/races/{race}/map", headers=member).json()["podium"]
    assert closed["leader_label"] == "Winner" and closed["race_finished"] is True

    with s["engine"].begin() as db:
        db.execute(text("DELETE FROM club_memberships WHERE club_id=:club AND user_id=:member"),
                   {"club": club, "member": s["member"]})
    assert c.get(f"/races/{race}/map", headers=member).status_code == 404


def test_simulated_arrivals_never_reach_the_member_podium(scenario):
    s = scenario
    c = s["client"]
    _, race, member_entry = club_race(s)
    with s["engine"].begin() as db:
        db.execute(text("""UPDATE clocking_events SET metadata=metadata||jsonb_build_object('simulated',true)
            WHERE entry_id=:entry"""), {"entry": member_entry})
    admin_podium = c.get(f"/races/{race}/map", headers=s["headers"](s["admin"])).json()["podium"]
    assert admin_podium["leader"]["simulated"] is True
    member_podium = c.get(f"/races/{race}/map", headers=s["headers"](s["member"])).json()["podium"]
    assert member_podium["leader"] is None and member_podium["boards"] == {}


def test_loft_profile_lists_race_pigeons_history_and_wins(scenario):
    s = scenario
    c = s["client"]
    _, race, _ = club_race(s)
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))
    loft = s["loft_member"]

    profile = c.get(f"/lofts/{loft}/profile?race_id={race}", headers=admin)
    assert profile.status_code == 200, profile.text
    data = profile.json()
    assert data["loft_name"] == "Test Loft" and data["verified"] is True
    assert data["coordinate_source"] == "manual" and data["has_photo"] is False
    assert data["race"]["distance_meters"] == 30000
    assert data["race"]["pigeons"] == [{
        "official_ring_number": f"TEST-{s['pigeon_member']}", "name": None, "arrived": True,
        "arrival_at": data["race"]["pigeons"][0]["arrival_at"],
        "display_speed": data["race"]["pigeons"][0]["display_speed"], "rank": 1,
        "leaderboard": "member", "qualifying_status": "qualified", "simulated": False}]
    assert data["history"][0]["won"] is True and data["history"][0]["top_three"] == 1
    assert data["summary"] == {"races": 1, "wins": 1, "top_three_finishes": 1, "best_rank": 1}

    own = c.get(f"/lofts/{loft}/profile", headers=member).json()
    assert own["is_own_loft"] is True and own["can_edit_photo"] is True and "race" not in own
    other = c.get(f"/lofts/{s['loft_guest']}/profile?race_id={race}", headers=member)
    assert other.status_code == 200, other.text  # Club members see each other's lofts.
    assert other.json()["can_edit_photo"] is False
    assert other.json()["race"]["pigeons"][0]["arrived"] is False
    assert c.get(f"/lofts/{loft}/profile", headers=guest).status_code == 403
    # The other guest's loft is outside the club.
    assert c.get(f"/lofts/{s['loft_other']}/profile", headers=member).status_code == 404
    assert c.get(f"/lofts/{uuid4()}/profile", headers=admin).status_code == 404


def image_bytes(fmt="JPEG", mode="RGB", size=(2400, 1600), gps=False):
    image = Image.new(mode, size, (30, 90, 160, 128) if mode == "RGBA" else (30, 90, 160))
    output = io.BytesIO()
    options = {}
    if gps:
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (9.0, 47.0, 0.0)}
        options["exif"] = exif.tobytes()
    image.save(output, format=fmt, **options)
    return output.getvalue()


def test_loft_photo_upload_is_owner_or_admin_only_and_strips_location(scenario):
    s = scenario
    c = s["client"]
    club_race(s)
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))
    path = f"/lofts/{s['loft_member']}/photo"

    def put(headers, body, content_type="image/jpeg"):
        return c.put(path, headers={**headers, "Content-Type": content_type}, content=body)

    uploaded = put(member, image_bytes(gps=True))
    assert uploaded.status_code == 200, uploaded.text
    assert (uploaded.json()["width"], uploaded.json()["height"]) == (1280, 853)

    stored = c.get(path, headers=admin)
    assert stored.status_code == 200 and stored.headers["content-type"] == "image/jpeg"
    photo = Image.open(io.BytesIO(stored.content))
    assert photo.format == "JPEG" and not photo.getexif().get_ifd(0x8825)
    assert c.get(path, headers=guest).status_code == 403
    assert c.get(path).status_code == 401

    transparent = put(admin, image_bytes("PNG", "RGBA", (400, 300)), "image/png")
    assert transparent.status_code == 200, transparent.text
    assert put(member, b"not an image").status_code == 422
    assert put(member, image_bytes("PNG"), "image/jpeg").status_code == 415  # Content mismatch.
    assert put(member, b"plain", "text/plain").status_code == 415
    assert put(member, b"").status_code == 422
    oversized = c.put(path, headers={**member, "Content-Type": "image/jpeg"},
                      content=b"\xff" * 10_000_001)
    assert oversized.status_code == 413

    other_loft = f"/lofts/{s['loft_guest']}/photo"
    assert c.put(other_loft, headers={**member, "Content-Type": "image/jpeg"},
                 content=image_bytes()).status_code == 403
    assert c.get(f"/lofts/{s['loft_member']}/profile", headers=member).json()["has_photo"] is True

    assert c.delete(path, headers=member).status_code == 200
    assert c.get(path, headers=admin).status_code == 404
    assert c.delete(path, headers=member).status_code == 404


def test_photo_permission_is_checked_before_the_upload_is_read(scenario):
    """Someone who may not change the photo is refused without the server buffering 10 MB.

    The body is streamed without a Content-Length header (as a chunked upload is), so only
    the order of the checks can refuse it with 403/404 instead of reading it and saying 413."""
    s = scenario
    c = s["client"]
    _, race, _ = club_race(s)
    member = s["headers"](s["member"])

    def oversized():
        for _ in range(11):
            yield b"\xff" * 1_000_000

    other_loft = c.put(f"/lofts/{s['loft_guest']}/photo",
                       headers={**member, "Content-Type": "image/jpeg"}, content=oversized())
    assert other_loft.status_code == 403, other_loft.text
    post = c.post(f"/races/{race}/feed", headers=member, json={"body": "Home safe"}).json()["id"]
    someone_elses = c.put(f"/races/{race}/feed/{post}/photo",
                          headers={**s["headers"](s["admin"]), "Content-Type": "image/jpeg"},
                          content=oversized())
    assert someone_elses.status_code == 404, someone_elses.text


def test_photo_over_the_pixel_limit_is_refused_before_decoding(scenario):
    """A small file that expands past 50 megapixels is refused, not decoded (Pillow only warns below 2x)."""
    s = scenario
    c = s["client"]
    club_race(s)
    huge = io.BytesIO()
    Image.new("L", (8000, 7000)).save(huge, format="PNG")  # 56 MP, a few hundred KB on disk.
    response = c.put(f"/lofts/{s['loft_member']}/photo",
                     headers={**s["headers"](s["member"]), "Content-Type": "image/png"},
                     content=huge.getvalue())
    assert response.status_code == 413, response.text
    assert "megapixels" in response.json()["detail"]


def test_photo_processing_does_not_stall_other_requests(scenario, monkeypatch):
    """Arrival time is the server receipt time: a photo being processed must not hold up
    other requests (such as arrival scans) on the single server process."""
    import asyncio
    import time

    import httpx

    from app.main import app
    from app.routers import race_map

    s = scenario
    club_race(s)
    original = race_map.normalized_jpeg

    def slow_normalize(raw, declared_format):
        time.sleep(1.0)  # Stands in for decoding a large photo on a slow CPU.
        return original(raw, declared_format)

    monkeypatch.setattr(race_map, "normalized_jpeg", slow_normalize)
    headers = {**s["headers"](s["member"]), "Content-Type": "image/jpeg"}

    async def scenario_run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Measured from the start: if processing blocks the event loop, even this
            # coroutine's own wake-up after 0.3 s is held back until the photo is done.
            started = time.perf_counter()
            upload = asyncio.create_task(
                client.put(f"/lofts/{s['loft_member']}/photo", headers=headers, content=image_bytes()))
            await asyncio.sleep(0.3)  # The upload is now inside photo processing.
            health = await client.get("/health")
            answered_after = time.perf_counter() - started
            return health, answered_after, await upload

    health, answered_after, upload = asyncio.run(scenario_run())
    assert upload.status_code == 200, upload.text
    assert health.status_code == 200
    # Unblocked: about 0.3 s. Blocked behind the 1 s photo: well over 1 s.
    assert answered_after < 0.8, f"/health answered after {answered_after:.2f}s, held up by a photo upload"
