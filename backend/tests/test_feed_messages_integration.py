"""Race feed (comments, notices, moderation) and private direct messages."""
import json
import os
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario, register, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def club_race(s):
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "Feed club"}).json()["id"]
    for user in ("member", "guest"):
        assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])}).status_code == 201
    race = c.post("/races", headers=admin, json={**schedule(), "club_id": club, "name": "Feed race",
                                                 "release_latitude": 10.0, "release_longitude": 125.6}).json()["id"]
    return club, race


def topics(c, race, headers):
    """System notices oldest first (the feed itself is newest first)."""
    posts = c.get(f"/races/{race}/feed", headers=headers).json()["posts"]
    return [p["topic"] for p in reversed(posts) if p["kind"] == "system"]


def test_feed_is_shared_by_the_club_and_moderated_by_admins(scenario):
    s = scenario
    c = s["client"]
    admin, member, guest, other = (s["headers"](s[k]) for k in ("admin", "member", "guest", "other"))
    _, race = club_race(s)

    assert c.get(f"/races/{race}/feed").status_code == 401
    assert c.get(f"/races/{race}/feed", headers=other).status_code == 404
    assert c.post(f"/races/{race}/feed", headers=other, json={"body": "hi"}).status_code == 404
    assert c.post(f"/races/{race}/feed", headers=guest, json={"body": "   "}).status_code == 422
    for headers, body in ((member, "Birds look strong today"), (guest, "Good luck everyone"), (admin, "Basketing at 5 AM")):
        assert c.post(f"/races/{race}/feed", headers=headers, json={"body": body}).status_code == 201
    posts = c.get(f"/races/{race}/feed", headers=guest).json()
    assert [p["body"] for p in posts["posts"]] == ["Basketing at 5 AM", "Good luck everyone", "Birds look strong today"]
    assert posts["can_moderate"] is False and [p["mine"] for p in posts["posts"]] == [False, True, False]
    assert posts["posts"][2]["author"]["name"] == "Test Account" and posts["posts"][2]["author"]["role"] == "member"
    assert "hidden_reason" not in posts["posts"][0]

    first = posts["posts"][2]["id"]
    assert c.post(f"/races/{race}/feed/{first}/hide", headers=member, json={"reason": "spam"}).status_code == 403
    assert c.post(f"/races/{race}/feed/{first}/hide", headers=admin, json={"reason": "Off topic"}).status_code == 200
    assert [p["body"] for p in c.get(f"/races/{race}/feed", headers=member).json()["posts"]] == \
        ["Basketing at 5 AM", "Good luck everyone"]
    admin_view = c.get(f"/races/{race}/feed", headers=admin).json()
    assert admin_view["can_moderate"] is True
    assert [(p["hidden"], p.get("hidden_reason")) for p in admin_view["posts"]][-1] == (True, "Off topic")
    assert c.post(f"/races/{race}/feed/{first}/hide", headers=admin, json={"reason": "Off topic"}).status_code == 404


def test_race_notices_are_posted_automatically_including_the_winner(scenario):
    s = scenario
    c = s["client"]
    admin, member = s["headers"](s["admin"]), s["headers"](s["member"])
    _, race = club_race(s)
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    entry = register(s, race, s["pigeon_member"], "RFID")
    current = c.get(f"/races/{race}/schedule", headers=admin).json()
    later_end = datetime.fromisoformat(current["scheduled_end_at"]) + timedelta(hours=1)
    moved = c.put(f"/races/{race}/schedule", headers=admin, json={
        "scheduled_release_at": current["scheduled_release_at"], "scheduled_end_at": later_end.isoformat(),
        "reason": "Truck delayed by rain"})
    assert moved.status_code == 200, moved.text
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"), {"id": race})
        db.execute(text("UPDATE race_entries SET distance_meters=30000 WHERE id=:id"), {"id": entry})
        db.execute(text("""INSERT INTO clocking_events(id,entry_id,method,device_id,idempotency_key,recorded_at,status,metadata)
            VALUES (:id,:entry,'RFID',:device,:key,now(),'pending',CAST(:meta AS jsonb))"""),
            {"id": uuid4(), "entry": entry, "device": s["device"], "key": str(uuid4()),
             "meta": json.dumps({"capture_mode": "automatic"})})
        db.execute(text("""UPDATE races SET scheduled_release_at=now()-interval '2 hours',
            scheduled_end_at=now()-interval '1 second' WHERE id=:id"""), {"id": race})
    assert topics(c, race, member) == ["opened", "rescheduled", "started", "closed", "winner"]
    posts = list(reversed(c.get(f"/races/{race}/feed", headers=member).json()["posts"]))
    assert "Truck delayed by rain" in posts[1]["body"]
    assert posts[-1]["body"].startswith(f"Winner: TEST-{s['pigeon_member']}") and "1000.00 m/min" in posts[-1]["body"]
    # Reading again never duplicates the notices.
    assert topics(c, race, admin) == ["opened", "rescheduled", "started", "closed", "winner"]


def test_direct_messages_are_private_to_club_members(scenario):
    s = scenario
    c = s["client"]
    admin, member, guest, other = (s["headers"](s[k]) for k in ("admin", "member", "guest", "other"))
    club_race(s)
    names = {row["id"]: row["role"] for row in c.get("/messages/contacts", headers=guest).json()}
    assert names == {str(s["admin"]): "admin", str(s["member"]): "member"}
    assert c.get("/messages/contacts", headers=other).json() == []

    to_member = f"/messages/with/{s['member']}"
    assert c.post(to_member, headers=other, json={"body": "hello"}).status_code == 404
    assert c.post(f"/messages/with/{s['guest']}", headers=guest, json={"body": "me"}).status_code == 404
    assert c.post(to_member, headers=guest, json={"body": "Is the truck leaving at 4?"}).status_code == 201
    assert c.get("/messages/unread", headers=member).json() == {"unread": 1}
    contacts = {row["id"]: row["unread"] for row in c.get("/messages/contacts", headers=member).json()}
    assert contacts[str(s["guest"])] == 1

    thread = c.get(f"/messages/with/{s['guest']}", headers=member).json()
    assert [(m["mine"], m["body"]) for m in thread["messages"]] == [(False, "Is the truck leaving at 4?")]
    assert c.get("/messages/unread", headers=member).json() == {"unread": 0}
    assert c.post(f"/messages/with/{s['guest']}", headers=member, json={"body": "Yes, 4 sharp"}).status_code == 201
    mine = c.get(to_member, headers=guest).json()["messages"]
    assert [(m["mine"], m["body"], m["read"]) for m in mine] == [
        (True, "Is the truck leaving at 4?", True), (False, "Yes, 4 sharp", True)]
    # The administrator cannot read a conversation they are not part of.
    with s["engine"].connect() as db:
        count = db.execute(text("SELECT count(*) FROM direct_messages WHERE sender_id=:a OR recipient_id=:a"),
                           {"a": s["admin"]}).scalar_one()
    assert count == 0
    assert c.get(f"/messages/with/{s['admin']}", headers=member).json()["messages"] == []


def test_social_feed_likes_replies_photos_and_tags(scenario):
    import io
    from PIL import Image
    s = scenario
    c = s["client"]
    admin, member, guest = (s["headers"](s[k]) for k in ("admin", "member", "guest"))
    _, race = club_race(s)
    checkin = c.post(f"/races/{race}/feed", headers=member, json={"tag": "checkin"})
    assert checkin.status_code == 201
    weather = c.post(f"/races/{race}/feed", headers=guest, json={"tag": "weather", "body": "Clear skies, light north wind"})
    post = weather.json()["id"]
    assert c.post(f"/races/{race}/feed", headers=guest, json={"tag": "storm", "body": "x"}).status_code == 422
    assert c.post(f"/races/{race}/feed", headers=guest, json={"body": ""}).status_code == 422

    # Likes toggle and count.
    assert c.post(f"/races/{race}/feed/{post}/like", headers=member).json() == {"post_id": post, "liked": True, "like_count": 1}
    assert c.post(f"/races/{race}/feed/{post}/like", headers=admin).json()["like_count"] == 2
    assert c.post(f"/races/{race}/feed/{post}/like", headers=member).json()["liked"] is False

    # Replies attach to a post; nested replies are refused.
    for headers, body in ((member, "Same here in Placer"), (admin, "Thanks for the report"), (member, "Wind turning east now")):
        assert c.post(f"/races/{race}/feed", headers=headers, json={"body": body, "parent_id": post}).status_code == 201
    reply_id = c.get(f"/races/{race}/feed/{post}/replies", headers=guest).json()["replies"][0]["id"]
    assert c.post(f"/races/{race}/feed", headers=guest, json={"body": "nested", "parent_id": reply_id}).status_code == 404
    assert c.post(f"/races/{race}/feed", headers=guest, json={"body": "x", "parent_id": post, "tag": "weather"}).status_code == 422

    feed = c.get(f"/races/{race}/feed", headers=guest).json()["posts"]
    top = {p["id"]: p for p in feed}
    assert [p["tag"] for p in feed] == ["weather", "checkin"]  # Replies are not top-level posts.
    assert top[post]["reply_count"] == 3 and [r["body"] for r in top[post]["replies"]] == \
        ["Thanks for the report", "Wind turning east now"]
    assert top[post]["like_count"] == 1 and top[post]["liked"] is False and top[post]["mine"] is True
    assert feed[1]["body"] == "Checked in at Test Loft." and feed[1]["author"]["loft_name"] == "Test Loft"

    # The author adds one photo; location data is stripped and others can view it.
    image = io.BytesIO()
    exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (9.0, 47.0, 0.0)}
    Image.new("RGB", (1600, 1200), (20, 120, 60)).save(image, format="JPEG", exif=exif.tobytes())
    path = f"/races/{race}/feed/{post}/photo"
    assert c.put(path, headers={**member, "Content-Type": "image/jpeg"}, content=image.getvalue()).status_code == 404
    assert c.put(path, headers={**guest, "Content-Type": "image/jpeg"}, content=image.getvalue()).status_code == 200
    shown = c.get(path, headers=member)
    assert shown.status_code == 200 and not Image.open(io.BytesIO(shown.content)).getexif().get_ifd(0x8825)
    assert c.get(f"/races/{race}/feed", headers=member).json()["posts"][0]["has_photo"] is True
