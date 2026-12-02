"""Contract for the single race access rule (club_access.race_viewer_role).

Feed, map and member standings all go through it; this table is the specification.
"""
import os

import pytest
from sqlalchemy import text

from test_postgres_e2e import scenario, schedule  # noqa: F401 (fixture)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def ok(code):
    return "ok" if code == 200 else code


def test_race_access_matrix(scenario):
    s = scenario
    c, admin = s["client"], s["headers"](s["admin"])
    club = c.post("/clubs", headers=admin, json={"name": "Access club"}).json()["id"]
    for user in ("member", "guest"):
        assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s[user])}).status_code == 201
    race = c.post("/races", headers=admin, json={**schedule(), "club_id": club, "name": "Access race",
                                                 "release_latitude": 10, "release_longitude": 125.6}).json()["id"]
    # "rival" is an administrator account that does not manage this club.
    with s["engine"].begin() as db:
        db.execute(text("UPDATE users SET role_code='president' WHERE id=:id"), {"id": s["other"]})
    rival = s["headers"](s["other"])

    def view(headers):
        return (ok(c.get(f"/races/{race}/feed", headers=headers).status_code),
                ok(c.get(f"/races/{race}/map", headers=headers).status_code),
                ok(c.get(f"/member/races/{race}/standings", headers=headers).status_code))

    member, guest = s["headers"](s["member"]), s["headers"](s["guest"])
    #                       feed   map   standings
    # Draft: members and guests follow the feed, standings wait for publication.
    assert view(admin) == ("ok", "ok", 403)       # standings is a member-only page
    assert view(member) == ("ok", "ok", 404)
    assert view(guest) == ("ok", 403, 403)
    assert view(rival) == (404, 403, 403)
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    assert view(member) == ("ok", "ok", "ok")
    assert view(guest) == ("ok", 403, 403)
    assert view(rival) == (404, 403, 403)

    # Leaving the club removes access everywhere at once.
    with s["engine"].begin() as db:
        db.execute(text("DELETE FROM club_memberships WHERE club_id=:club AND user_id=:u"),
                   {"club": club, "u": s["member"]})
    assert view(member) == (404, 404, 404)
