"""Race management: creation, schedule, race director, registration and start."""
from datetime import timedelta
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from ..database import get_db, transaction_time
from ..schemas import RaceCreate, RaceDirector, RaceSchedule, ValidationPolicy
from ..auth import current_user, require_admin
from ..club_access import check_race_admin, require_race_admin
from .feed_messages import post_system
from ..race_schedule import (close_expired_races, is_race_official, record_change,
                             schedule_summary, start_window)

router = APIRouter(prefix="/races", tags=["races"], )

RACE_COLUMNS = """id,club_id,created_by,name,status,scheduled_release_at,scheduled_end_at,
    actual_release_at,race_director_id"""


def check_director(db: Session, club_id, user_id) -> None:
    """A race director must be an active member, guest or admin of the race's club."""
    allowed = db.execute(text("""SELECT EXISTS(SELECT 1 FROM users u
        JOIN club_memberships m ON m.user_id=u.id
        WHERE u.id=:user AND u.status='active' AND u.role_code<>'guest' AND m.club_id=:club)"""),
        {"user": user_id, "club": club_id}).scalar()
    if not allowed:
        raise HTTPException(422, "The race director must be an active member or official of the race's club")


def locked_race(db: Session, race_id: UUID) -> dict:
    race = db.execute(text(f"SELECT {RACE_COLUMNS} FROM races WHERE id=:id FOR UPDATE"),
                      {"id": race_id}).mappings().first()
    if race is None:
        raise HTTPException(404, "Race not found")
    return dict(race)


def audit(db: Session, actor_id, action: str, race_id) -> None:
    db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
        VALUES (:actor,:action,'race',:id)"""), {"actor": actor_id, "action": action, "id": race_id})


@router.post("", status_code=201)
def create_race(payload: RaceCreate, db: Session = Depends(get_db), actor: dict = Depends(require_admin)):
    rid = uuid4()
    with db.begin():
        # Serialize the transition from historical races to the first club.
        db.execute(text("SELECT pg_advisory_xact_lock(7462091323)"))
        club_id = payload.club_id
        if club_id is None:
            club_id = db.execute(text("SELECT id FROM clubs LIMIT 1")).scalar_one_or_none()
        if club_id is not None:
            allowed = db.execute(text("""SELECT EXISTS(SELECT 1 FROM club_memberships
                WHERE club_id=:club AND user_id=:actor AND club_role='admin')"""),
                {"club": club_id, "actor": actor["id"]}).scalar()
            if not allowed:
                raise HTTPException(403, "Club administrator required")
        if payload.race_director_id is not None:
            if actor["role_code"] != "chairman":
                raise HTTPException(403, "Only the chairman chooses the race director")
            if club_id is None:
                raise HTTPException(422, "A race director can only be assigned to a club race")
            check_director(db, club_id, payload.race_director_id)
        db.execute(text("""
            INSERT INTO races(id,club_id,name,release_latitude,release_longitude,scheduled_release_at,
              scheduled_end_at,race_director_id,minimum_speed_mpm,maximum_speed_mpm,clock_tolerance_seconds,
              display_speed_unit,guest_ranking_mode,status,created_by)
            VALUES (:id,:club,:name,:lat,:lon,:scheduled,:end,:director,:minimum,:maximum,:tolerance,:unit,:mode,
              'draft',:actor)
        """), {"id":rid,"club":club_id,"name":payload.name,"lat":payload.release_latitude,
                 "lon":payload.release_longitude,"scheduled":payload.scheduled_release_at,
                 "end":payload.scheduled_end_at,"director":payload.race_director_id,
                 "minimum":payload.minimum_speed_mpm,"unit":payload.display_speed_unit,
                 "maximum":payload.maximum_speed_mpm,"tolerance":payload.clock_tolerance_seconds,
                 "mode":payload.guest_ranking_mode,"actor":actor["id"]})
        if payload.scheduled_release_at or payload.scheduled_end_at:
            record_change(db, rid, actor["id"], "draft", None, (None, None),
                          (payload.scheduled_release_at, payload.scheduled_end_at))
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id,after_state)
            VALUES (:actor,'race.created','race',:id, jsonb_build_object('name',CAST(:name AS text)))"""),
            {"actor":actor["id"],"id":rid,"name":payload.name})
    return {"id":rid,"club_id":club_id,"name":payload.name,"status":"draft","guest_ranking_mode":payload.guest_ranking_mode,
            "maximum_speed_mpm":payload.maximum_speed_mpm,"clock_tolerance_seconds":payload.clock_tolerance_seconds,
            "scheduled_release_at":payload.scheduled_release_at,"scheduled_end_at":payload.scheduled_end_at,
            "race_director_id":payload.race_director_id}

@router.get("")
def list_races(db: Session = Depends(get_db), actor: dict = Depends(require_admin)):
    close_expired_races()
    rows = db.execute(text("""SELECT r.id,r.club_id,r.name,r.status,r.guest_ranking_mode,
        r.minimum_speed_mpm,r.maximum_speed_mpm,r.clock_tolerance_seconds,r.display_speed_unit,
        r.scheduled_release_at,r.scheduled_end_at,r.actual_release_at,r.race_director_id FROM races r
        WHERE (r.club_id IS NULL AND r.created_by=:actor)
           OR EXISTS(SELECT 1 FROM club_memberships m WHERE m.club_id=r.club_id
                     AND m.user_id=:actor AND m.club_role='admin')
        ORDER BY r.created_at DESC LIMIT 100"""), {"actor": actor["id"]})
    return [dict(row._mapping) for row in rows]


@router.get("/directing")
def races_i_direct(db: Session = Depends(get_db), actor: dict = Depends(current_user)):
    """Races where the signed-in user is the race director (any role but guest)."""
    close_expired_races()
    rows = db.execute(text("""SELECT id,name,status,scheduled_release_at,scheduled_end_at,actual_release_at
        FROM races WHERE race_director_id=:actor AND status IN ('draft','open','active','closed')
        ORDER BY coalesce(scheduled_release_at,created_at) DESC LIMIT 50"""), {"actor": actor["id"]})
    return [dict(row._mapping) for row in rows]


@router.get("/{race_id}/schedule")
def get_schedule(race_id: UUID, db: Session = Depends(get_db), actor: dict = Depends(current_user)):
    close_expired_races(race_id)
    race = db.execute(text(f"SELECT {RACE_COLUMNS} FROM races WHERE id=:id"), {"id": race_id}).mappings().first()
    if race is None:
        raise HTTPException(404, "Race not found")
    race = dict(race)
    official = is_race_official(db, actor, race)
    admin = False
    if actor["role_code"] in ("chairman", "president"):
        try:
            check_race_admin(db, actor, race_id)
            admin = True
        except HTTPException:
            pass
    if not (official or admin):
        member = db.execute(text("""SELECT EXISTS(SELECT 1 FROM club_memberships
            WHERE club_id=:club AND user_id=:actor)"""), {"club": race["club_id"], "actor": actor["id"]}).scalar()
        if not member:
            raise HTTPException(404, "Race not found")
    summary = schedule_summary(db, race_id)
    opens, closes = start_window(race)
    now = summary["server_time"]
    return {"race_id": race_id, "race_name": race["name"], **summary,
            "can_start": official and race["status"] == "open" and opens is not None and opens <= now <= closes
                         and (race["scheduled_end_at"] is None or now < race["scheduled_end_at"]),
            "can_reschedule": (admin and race["status"] == "draft") or (official and race["status"] in ("draft", "open", "active")
                                                                        and summary["status"] != "closed"),
            "can_assign_director": admin and actor["role_code"] == "chairman" and race["status"] in ("draft", "open"),
            "is_race_official": official}


@router.put("/{race_id}/schedule")
def set_schedule(race_id: UUID, payload: RaceSchedule, db: Session = Depends(get_db),
                 actor: dict = Depends(current_user)):
    close_expired_races(race_id)
    with db.begin():
        race = locked_race(db, race_id)
        now = transaction_time(db)
        status = race["status"]
        if status == "draft":
            # Initial planning: any administrator of the race, or a race official.
            if not is_race_official(db, actor, race):
                if actor["role_code"] not in ("chairman", "president"):
                    raise HTTPException(403, "Race officials only")
                check_race_admin(db, actor, race_id)
        else:
            if not is_race_official(db, actor, race):
                raise HTTPException(403, "Only the chairman or this race's director can reschedule")
            if not payload.reason or len(payload.reason) < 8:
                raise HTTPException(422, "Give a reason of at least 8 characters for the schedule change")
        if status in ("closed", "finalized", "cancelled"):
            raise HTTPException(409, "The race has ended; its schedule can no longer change")
        previous = (race["scheduled_release_at"], race["scheduled_end_at"])
        new_release, new_end = payload.scheduled_release_at, payload.scheduled_end_at
        if status in ("draft", "open"):
            if new_release <= now:
                raise HTTPException(422, "The release time must be in the future")
        elif status == "active":
            if new_release != race["scheduled_release_at"]:
                raise HTTPException(409, "The race has started; only the end time can change")
            if race["scheduled_end_at"] is not None and new_end <= race["scheduled_end_at"]:
                raise HTTPException(409, "After the start, the end time can only be extended")
            if new_end <= now:
                raise HTTPException(422, "The new end time must be in the future")
        if previous == (new_release, new_end):
            raise HTTPException(409, "The schedule is unchanged")
        db.execute(text("UPDATE races SET scheduled_release_at=:release,scheduled_end_at=:end WHERE id=:id"),
                   {"release": new_release, "end": new_end, "id": race_id})
        record_change(db, race_id, actor["id"], status, payload.reason, previous, (new_release, new_end))
        audit(db, actor["id"], "race.schedule_set" if status == "draft" else "race.rescheduled", race_id)
        if status != "draft":
            post_system(db, race_id, "rescheduled", f"Schedule changed by {actor['full_name']}. Reason: {payload.reason}")
    return {"race_id": race_id, "status": status, "scheduled_release_at": new_release,
            "scheduled_end_at": new_end}


@router.put("/{race_id}/director")
def set_director(race_id: UUID, payload: RaceDirector, db: Session = Depends(get_db),
                 actor: dict = Depends(require_race_admin)):
    if actor["role_code"] != "chairman":
        raise HTTPException(403, "Only the chairman chooses the race director")
    with db.begin():
        race = locked_race(db, race_id)
        if race["status"] not in ("draft", "open"):
            raise HTTPException(409, "The race director can only change before the race starts")
        if payload.user_id is not None:
            if race["club_id"] is None:
                raise HTTPException(422, "A race director can only be assigned to a club race")
            check_director(db, race["club_id"], payload.user_id)
        db.execute(text("UPDATE races SET race_director_id=:user WHERE id=:id"),
                   {"user": payload.user_id, "id": race_id})
        audit(db, actor["id"], "race.director_assigned" if payload.user_id else "race.director_removed", race_id)
    return {"race_id": race_id, "race_director_id": payload.user_id}


@router.put('/{race_id}/validation-policy')
def set_validation_policy(race_id: UUID, payload: ValidationPolicy,
                          db: Session = Depends(get_db), actor: dict = Depends(require_race_admin)):
    with db.begin():
        race = db.execute(text('SELECT status,minimum_speed_mpm FROM races WHERE id=:id FOR UPDATE'),
                          {'id': race_id}).mappings().one()
        if race['status'] != 'draft':
            raise HTTPException(409, 'Validation policy can only change before registration opens')
        if payload.maximum_speed_mpm <= float(race['minimum_speed_mpm']):
            raise HTTPException(422, 'Maximum speed must exceed minimum speed')
        db.execute(text('''UPDATE races SET maximum_speed_mpm=:maximum,clock_tolerance_seconds=:tolerance
            WHERE id=:id'''), {'id': race_id, 'maximum': payload.maximum_speed_mpm,
                              'tolerance': payload.clock_tolerance_seconds})
        db.execute(text('''INSERT INTO audit_logs(actor_id,action,entity_type,entity_id,after_state)
            VALUES (:actor,'race.validation_policy_updated','race',:id,
             jsonb_build_object('maximum_speed_mpm',CAST(:maximum AS numeric),'clock_tolerance_seconds',CAST(:tolerance AS integer)))'''),
            {'actor': actor['id'], 'id': race_id, 'maximum': payload.maximum_speed_mpm,
             'tolerance': payload.clock_tolerance_seconds})
    return {'race_id': race_id, **payload.model_dump()}

@router.post("/{race_id}/open")
def open_race(race_id: UUID, db: Session = Depends(get_db), actor: dict = Depends(require_race_admin)):
    with db.begin():
        race = locked_race(db, race_id)
        if race["status"] != "draft": raise HTTPException(409,"Only draft races can be opened")
        if race["scheduled_release_at"] is None or race["scheduled_end_at"] is None:
            raise HTTPException(409, "Set the release time and race end before opening registration")
        if race["scheduled_release_at"] <= transaction_time(db) - timedelta(minutes=1):
            raise HTTPException(409, "The scheduled release time has passed; reschedule before opening")
        db.execute(text("UPDATE races SET status='open' WHERE id=:id"), {"id":race_id})
        audit(db, actor["id"], "race.opened", race_id)
        post_system(db, race_id, "opened", "Registration is open.")
    return {"id":race_id,"status":"open"}


@router.post("/{race_id}/activate")
def activate_race(race_id: UUID, db: Session = Depends(get_db),
                  actor: dict = Depends(current_user)):
    """Start the race: record the actual release time on the server.

    Only the chairman or the race's director, and only within the start window
    around the scheduled release time.
    """
    with db.begin():
        race = locked_race(db, race_id)
        if not is_race_official(db, actor, race):
            raise HTTPException(403, "Only the chairman or this race's director can start the race")
        if race["status"] != "open":
            raise HTTPException(409, "Only races with open registration can be started")
        now = transaction_time(db)
        opens, closes = start_window(race)
        if opens is None or race["scheduled_end_at"] is None:
            raise HTTPException(409, "Set the release time and race end before starting")
        if not opens <= now <= closes:
            raise HTTPException(409, "The race can only start within 30 minutes of its scheduled release; "
                                     "reschedule if the release is delayed")
        if now >= race["scheduled_end_at"]:
            raise HTTPException(409, "The scheduled race end has passed")
        db.execute(text("""
            UPDATE races SET status='active',actual_release_at=:now WHERE id=:id
        """), {"id":race_id,"now":now})
        audit(db, actor["id"], "race.activated", race_id)
        post_system(db, race_id, "started", f"Race started by {actor['full_name']}. Pigeons released.")
    return {"id":race_id,"status":"active","actual_release_at":now,
            "scheduled_end_at":race["scheduled_end_at"]}
