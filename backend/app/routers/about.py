"""Public version and release notes for the in-app Help page."""
import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter

from ..version import VERSION

router = APIRouter(tags=["about"])

# The changelog sits at the repository root; the API runs from backend/.
CHANGELOG = Path(__file__).resolve().parents[3] / "CHANGELOG.md"
RELEASE_LIMIT = 6


def clean(line: str) -> str:
    """Markdown emphasis and code marks removed; the page shows plain text."""
    return re.sub(r"[`*]", "", line).strip()


@lru_cache(maxsize=1)
def releases() -> list[dict]:
    try:
        lines = CHANGELOG.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found, release, section = [], None, None
    for line in lines:
        if line.startswith("## "):
            title = clean(line[3:]).strip("[]").replace("] ", " ").replace("]", "")
            if title.lower() == "unreleased":
                title = "Latest changes (not yet in a release)"
            release = {"title": title, "sections": [], "released": "unreleased" not in line.lower()}
            found.append(release)
            section = None
        elif release is not None and line.startswith("### "):
            section = {"title": clean(line[4:]), "items": []}
            release["sections"].append(section)
        elif release is not None and line.startswith("- "):
            if section is None:
                section = {"title": "Changes", "items": []}
                release["sections"].append(section)
            section["items"].append(clean(line[2:]))
        elif release is not None and section is not None and section["items"] and line.startswith("  ") and line.strip():
            section["items"][-1] += " " + clean(line)  # Wrapped bullet continuation.
    return [r for r in found if r["sections"]][:RELEASE_LIMIT]


@router.get("/version")
def version():
    return {"version": VERSION, "official_clocking_enabled": False}


@router.get("/whats-new")
def whats_new():
    return {"version": VERSION, "releases": releases()}
