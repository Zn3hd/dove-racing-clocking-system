"""Race schedule rules shared by race endpoints and clocking ingestion.

A race's release and end times are set before registration opens. Only the
chairman (as club administrator) or the race's assigned race director can start
the race, and only close to the scheduled release time. Clocking closes
automatically at the scheduled end; nobody has to press anything. Every schedule
change after the draft stage needs a reason and is visible to the whole club.
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import get_engine

START_WINDOW = timedelta(minutes=30)
STARTING_ROLES = ("chairman",)
CHANGE_HISTORY_LIMIT = 50


def close_expired_races(race_id=None) -> None:
    """Close active races whose scheduled end has passed.

    Uses its own connection, so call it before the request opens a transaction
    that locks the race row. Failures never block the caller: arrivals still
    refuse late evidence by comparing receipt time with the scheduled end.
    """
    try:
        with get_engine().begin() as connection:
            closed = connection.execute(text("""
                UPDATE races SET status='closed', closed_at=scheduled_end_at
                WHERE status='active' AND scheduled_end_at <= now()
                  AND (CAST(:race AS uuid) IS NULL OR id=CAST(:race AS uuid))
                RETURNING id
            """), {"race": str(race_id) if race_id else None}).scalars().all()
            for closed_id in closed:
                connection.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
                    VALUES (NULL,'race.closed_at_scheduled_end','race',:id)"""), {"id": closed_id})
    except SQLAlchemyError:
        pass


def require_open_clocking(race_end, now) -> None:
    """Refuse arrival evidence received at or after the scheduled end."""
    if race_end is not None and now >= race_end:
        raise HTTPException(409, "Clocking closed at the scheduled race end")


def is_race_official(db, actor: dict, race: dict) -> bool:
    """The chairman administering the race's club, or the race's own race director."""
    if race.get("race_director_id") is not None and race["race_director_id"] == actor["id"]:
        return True
    if actor["role_code"] not in STARTING_ROLES:
        return False
    if race["club_id"] is None:
        return race["created_by"] == actor["id"]
    return bool(db.execute(text("""SELECT EXISTS(SELECT 1 FROM club_memberships
        WHERE club_id=:club AND user_id=:actor AND club_role='admin')"""),
        {"club": race["club_id"], "actor": actor["id"]}).scalar())


def start_window(race: dict):
    release = race.get("scheduled_release_at")
    if release is None:
        return None, None
    return release - START_WINDOW, release + START_WINDOW


def schedule_summary(db, race_id) -> dict:
    """Public schedule details for every viewer of the race."""
    race = db.execute(text("""
        SELECT r.status,r.scheduled_release_at,r.scheduled_end_at,r.actual_release_at,r.closed_at,
               r.race_director_id,u.full_name AS race_director_name
        FROM races r LEFT JOIN users u ON u.id=r.race_director_id WHERE r.id=:id
    """), {"id": race_id}).mappings().one()
    changes = db.execute(text("""
        SELECT c.changed_at,c.race_status,c.reason,c.previous_release_at,c.new_release_at,
               c.previous_end_at,c.new_end_at,u.full_name AS changed_by_name
        FROM race_schedule_changes c LEFT JOIN users u ON u.id=c.changed_by
        WHERE c.race_id=:id ORDER BY c.changed_at DESC LIMIT :limit
    """), {"id": race_id, "limit": CHANGE_HISTORY_LIMIT}).mappings().all()
    opens, closes = start_window(race)
    now = datetime.now(timezone.utc)
    status = race["status"]
    if status == "active" and race["scheduled_end_at"] is not None and now >= race["scheduled_end_at"]:
        status = "closed"  # Shown as closed even before the row is updated.
    return {
        "status": status, "scheduled_release_at": race["scheduled_release_at"],
        "scheduled_end_at": race["scheduled_end_at"], "actual_release_at": race["actual_release_at"],
        "closed_at": race["closed_at"] or (race["scheduled_end_at"] if status == "closed"
                                           and race["status"] == "active" else None),
        "race_director": ({"id": race["race_director_id"], "full_name": race["race_director_name"]}
                          if race["race_director_id"] else None),
        "start_window_opens_at": opens, "start_window_closes_at": closes,
        "start_window_minutes": int(START_WINDOW.total_seconds() // 60),
        "server_time": now,
        "changes": [dict(row) for row in changes],
    }


def record_change(db, race_id, actor_id, status, reason, previous, new) -> None:
    db.execute(text("""
        INSERT INTO race_schedule_changes(race_id,changed_by,race_status,reason,previous_release_at,
            new_release_at,previous_end_at,new_end_at)
        VALUES (:race,:actor,:status,:reason,:old_release,:new_release,:old_end,:new_end)
    """), {"race": race_id, "actor": actor_id, "status": status, "reason": reason,
           "old_release": previous[0], "new_release": new[0], "old_end": previous[1], "new_end": new[1]})
