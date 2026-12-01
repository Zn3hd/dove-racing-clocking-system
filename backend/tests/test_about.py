"""Version and release notes endpoints used by the in-app Help page."""
from fastapi.testclient import TestClient

from app.main import app
from app.version import VERSION


def test_version_is_public_and_matches_health():
    client = TestClient(app)
    assert client.get("/version").json() == {"version": VERSION, "official_clocking_enabled": False}
    assert client.get("/health").json()["version"] == VERSION


def test_whats_new_lists_the_current_release_first_from_the_changelog():
    data = TestClient(app).get("/whats-new").json()
    assert data["version"] == VERSION
    released = [r for r in data["releases"] if r["released"]]
    first = released[0]
    assert first["title"].startswith(VERSION)
    # Unreleased entries, when there are any, come first under a plain label.
    assert all(r["title"] == "Latest changes (not yet in a release)" for r in data["releases"] if not r["released"])
    titles = [section["title"] for section in first["sections"]]
    assert "Race feed and messages" in titles
    items = [item for section in first["sections"] for item in section["items"]]
    assert items and all("`" not in item and "**" not in item for item in items)


def test_help_page_is_served_without_signing_in():
    page = TestClient(app).get("/dashboard/help.html")
    assert page.status_code == 200 and "What's new" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
