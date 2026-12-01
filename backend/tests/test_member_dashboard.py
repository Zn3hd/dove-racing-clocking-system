"""Member dashboard access and owner-scoping integration checks."""
import os
import pytest
from sqlalchemy import text
from test_postgres_e2e import scenario, make_race, register, schedule

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL required"
)


def test_member_overview_requires_member_role_and_scopes_private_data(scenario):
    s = scenario
    c = s["client"]
    endpoint = "/member/overview"
    assert c.get(endpoint).status_code == 401
    assert c.get(endpoint, headers=s["headers"](s["admin"])).status_code == 403
    assert c.get(endpoint, headers=s["headers"](s["guest"])).status_code == 403

    race = make_race(s)
    member_entry = register(s, race, s["pigeon_member"], "RFID")
    guest_entry = register(s, race, s["pigeon_guest"], "QR")
    response = c.get(endpoint, headers=s["headers"](s["member"]))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["official"] is False
    assert data["refresh_after_seconds"] == 15
    assert {p["id"] for p in data["pigeons"]} == {str(s["pigeon_member"])}
    assert {e["entry_id"] for e in data["race_entries"]} == {member_entry}
    assert guest_entry not in str(data)
    assert str(s["pigeon_guest"]) not in str(data)


def test_member_dashboard_static_assets_are_served_without_admin_access(scenario):
    client = scenario["client"]
    for path, expected in (
        ("/dashboard/member.html", "Race day"),
        ("/dashboard/member.css", ".shell"),
        ("/dashboard/member.js", "/member/overview"),
    ):
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert expected in response.text
        assert "no-store" in response.headers["cache-control"]
        assert "default-src 'self'" in response.headers["content-security-policy"]


def test_member_standings_are_scoped_and_do_not_expose_private_identifiers(scenario):
    s = scenario
    c = s["client"]
    race = make_race(s)
    register(s, race, s["pigeon_member"], "RFID")
    endpoint = f"/member/races/{race}/standings"
    assert c.get(endpoint).status_code == 401
    assert c.get(endpoint, headers=s["headers"](s["admin"])).status_code == 403
    assert c.get(endpoint, headers=s["headers"](s["guest"])).status_code == 403
    response = c.get(endpoint, headers=s["headers"](s["member"]))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["official"] is False
    assert result["entries"] == []
    assert "device_id" not in response.text
    assert "rfid_uid" not in response.text


def test_removed_club_member_cannot_read_shared_race_standings(scenario):
    s=scenario;c=s['client'];admin=s['headers'](s['admin'])
    club=c.post('/clubs',headers=admin,json={'name':'Revocable standings access'}).json()['id']
    assert c.post(f'/clubs/{club}/members',headers=admin,json={'user_id':str(s['member'])}).status_code==201
    created=c.post('/races',headers=admin,json={**schedule(),'club_id':club,'name':'Member access race',
        'release_latitude':10,'release_longitude':125.6})
    assert created.status_code==201,created.text
    race=created.json()['id']
    assert c.post(f'/races/{race}/open',headers=admin).status_code==200
    register(s,race,s['pigeon_member'],'RFID')
    endpoint=f'/member/races/{race}/standings';headers=s['headers'](s['member'])
    assert c.get(endpoint,headers=headers).status_code==200
    with s['engine'].begin() as db:
        db.execute(text('DELETE FROM club_memberships WHERE club_id=:club AND user_id=:member'),
                   {'club':club,'member':s['member']})
    assert c.get(endpoint,headers=headers).status_code==404


def test_member_standings_exclude_simulated_arrivals_before_ranking(scenario):
    from uuid import uuid4
    s = scenario
    c = s["client"]
    admin = s["headers"](s["admin"])
    race = make_race(s)
    entry = register(s, race, s["pigeon_member"], "RFID")
    assert c.post(f"/races/{race}/activate", headers=admin).status_code == 200
    with s["engine"].begin() as db:
        db.execute(text("UPDATE races SET actual_release_at=now()-interval '30 minutes' WHERE id=:id"),
                   {"id": race})
        db.execute(text("UPDATE race_entries SET distance_meters=30000 WHERE id=:id"), {"id": entry})
    simulated = c.post("/clocking/rfid/simulate", headers=admin, json={
        "race_id": race, "device_id": str(s["device"]), "rfid_uid": f"RFID-{s['ring']}",
        "idempotency_key": str(uuid4())})
    assert simulated.status_code == 202, simulated.text
    admin_view = c.get(f"/races/{race}/live", headers=admin).json()
    assert [e["capture_mode"] for e in admin_view["entries"]] == ["simulated"]
    member_view = c.get(f"/member/races/{race}/standings", headers=s["headers"](s["member"]))
    assert member_view.status_code == 200, member_view.text
    assert member_view.json()["entries"] == []
    assert member_view.json()["arrived_entries"] == 0


def test_club_members_follow_published_races_without_an_entry(scenario):
    s = scenario; c = s["client"]; admin = s["headers"](s["admin"]); member = s["headers"](s["member"])
    club = c.post("/clubs", headers=admin, json={"name": "Followers club"}).json()["id"]
    assert c.post(f"/clubs/{club}/members", headers=admin, json={"user_id": str(s["member"])}).status_code == 201
    race = c.post("/races", headers=admin, json={**schedule(), "club_id": club, "name": "Open to follow",
                                                 "release_latitude": 10, "release_longitude": 125.6}).json()["id"]
    standings = f"/member/races/{race}/standings"
    # Drafts stay with the officials.
    assert race not in [r["id"] for r in c.get("/member/overview", headers=member).json()["races"]]
    assert c.get(standings, headers=member).status_code == 404
    assert c.post(f"/races/{race}/open", headers=admin).status_code == 200
    races = c.get("/member/overview", headers=member).json()["races"]
    assert {"id": race, "name": "Open to follow", "status": "open"} in races
    assert c.get(standings, headers=member).status_code == 200
    assert c.post(f"/races/{race}/feed", headers=admin, json={"body": "Basketing tonight at 7"}).status_code == 201
    bodies = [p["body"] for p in c.get(f"/races/{race}/feed", headers=member).json()["posts"]]
    assert "Basketing tonight at 7" in bodies
    # Members of other clubs still cannot see it.
    assert c.get(standings, headers=s["headers"](s["other"])).status_code in (403, 404)
