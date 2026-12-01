"""Race closing and conservative official finalization.

Simulated RFID and QR-only evidence are not sufficient for official
certification in V1: trusted arrival verification is still outstanding.
This module implements safe state transitions and blocks premature publishing.
"""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from ..club_access import require_race_admin
from ..database import get_db

router = APIRouter(prefix="/races", tags=["finalization"])

@router.post("/{race_id}/close")
def close_race(race_id: UUID, db: Session = Depends(get_db),
               actor: dict = Depends(require_race_admin)):
    with db.begin():
        race = db.execute(text("SELECT status,scheduled_end_at FROM races WHERE id=:id FOR UPDATE"),
                          {"id":race_id}).mappings().first()
        if race is None:
            raise HTTPException(404, "Race not found")
        if race["status"] != "active":
            raise HTTPException(409, "Only active races may be closed")
        if race["scheduled_end_at"] is not None:
            # Closing early could cut out pigeons still flying, so it is allowed only
            # when every registered entry already has an arrival that was not rejected.
            waiting = db.execute(text("""SELECT count(*) FROM race_entries e
                WHERE e.race_id=:race AND e.status='registered' AND NOT EXISTS(
                    SELECT 1 FROM clocking_events c WHERE c.entry_id=e.id AND c.status IN ('pending','valid')
                      AND NOT EXISTS(SELECT 1 FROM clocking_reviews r WHERE r.event_id=c.id AND r.decision='reject'))"""),
                {"race": race_id}).scalar_one()
            if waiting:
                raise HTTPException(409, f"{waiting} registered pigeon(s) have not arrived. The race closes "
                                         "automatically at its scheduled end; extend the end if needed.")
        db.execute(text("UPDATE races SET status='closed',closed_at=now() WHERE id=:id"), {"id":race_id})
        from .feed_messages import post_system
        post_system(db, race_id, "closed", "Clocking closed early: every registered pigeon has arrived.")
        db.execute(text("""
            INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'race.closed','race',:race)
        """), {"actor":actor["id"],"race":race_id})
    return {"race_id":race_id,"status":"closed","official":False}

@router.post("/{race_id}/finalize")
def finalize_race(race_id: UUID, db: Session = Depends(get_db),
                  actor: dict = Depends(require_race_admin)):
    """Fail closed until trustworthy hardware/guest evidence is implemented.

    The current RFID route is explicitly a simulator and QR scan is a
    self-submitted event. Human approval alone cannot establish an
    independently verified arrival. Never publish these as official.
    """
    with db.begin():
        race = db.execute(text("SELECT status FROM races WHERE id=:id FOR UPDATE"),
                          {"id":race_id}).scalar_one_or_none()
        if race is None:
            raise HTTPException(404, "Race not found")
        if race != "closed":
            raise HTTPException(409, "Only closed races may be finalized")
        raise HTTPException(
            409,
            "Official finalization is disabled until trusted RFID ingestion, "
            "independent guest arrival verification, and acceptance rules "
            "have been implemented and tested."
        )
