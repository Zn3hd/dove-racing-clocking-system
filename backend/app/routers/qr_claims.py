"""Scan first, sign in after.

A guest or member scans their race clocking QR the moment the pigeon arrives,
before signing in. The server records that moment as the arrival time and keeps
the scan as a claim. It only counts once the entry's owner signs in and confirms
it within CONFIRM_WINDOW; the confirmed arrival keeps the scan's receipt time.

Possession of a QR label is still not enough to clock: an unconfirmed claim never
reaches standings, and the owner and administrators can see stray claims.
"""
import json
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import current_user
from ..club_access import check_entry_membership, require_race_admin
from ..database import get_db, transaction_time
from ..race_schedule import require_open_clocking
from ..rate_limits import client_address, consume
from .clocking import lock_qr_race, token_hash

router = APIRouter(prefix="/clocking/qr/claims", tags=["qr-claims"])

CONFIRM_WINDOW = timedelta(minutes=10)
MAX_PENDING_PER_ENTRY = 5
QR_ROLES = ("guest", "member")


class ClaimRequest(BaseModel):
    entry_id: UUID
    token: str = Field(min_length=32, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")
    scan_id: UUID
    capture_source: Literal["manual", "usb_qr", "web_camera"] = "web_camera"


def claim_view(row, now: datetime) -> dict:
    expired = row["status"] == "pending" and now > row["confirm_by"]
    return {"claim_id": row["id"], "entry_id": row["entry_id"], "received_at": row["received_at"],
            "confirm_by": row["confirm_by"], "status": "expired" if expired else row["status"],
            "event_id": row["event_id"], "server_time": now, "official_result_created": False}


@router.post("", status_code=202)
def create_claim(payload: ClaimRequest, request: Request, db: Session = Depends(get_db)):
    """Record a scan before sign-in. No account needed; the QR label proves nothing on its own."""
    consume("qr_claim_ip", client_address(request), 120)
    consume("qr_claim_entry", payload.entry_id, 20)
    hashed = token_hash(payload.token)
    with db.begin():
        lock_qr_race(db, payload.entry_id)
        existing = db.execute(text("""
            SELECT c.id,c.entry_id,c.received_at,c.confirm_by,c.status,c.event_id,t.token_hash
            FROM qr_scan_claims c JOIN qr_tokens t ON t.id=c.qr_token_id WHERE c.scan_id=:scan
        """), {"scan": payload.scan_id}).mappings().first()
        now = transaction_time(db)
        if existing:
            # A retried upload of the same scan returns the original receipt time.
            if existing["entry_id"] != payload.entry_id or existing["token_hash"] != hashed:
                raise HTTPException(409, "Scan identifier already used")
            return {**claim_view(existing, now), "duplicate_request": True}
        entry = db.execute(text("""
            SELECT e.id,e.pigeon_id,e.race_id,e.expected_method,e.status,r.status AS race_status,
                   r.actual_release_at,r.scheduled_end_at
            FROM race_entries e JOIN races r ON r.id=e.race_id WHERE e.id=:entry FOR UPDATE OF e
        """), {"entry": payload.entry_id}).mappings().first()
        if (entry is None or entry["expected_method"] != "QR" or entry["status"] != "registered"
                or entry["race_status"] != "active" or entry["actual_release_at"] is None):
            raise HTTPException(409, "This entry is not accepting QR arrivals")
        qr = db.execute(text("""SELECT id FROM qr_tokens WHERE token_hash=:hash AND pigeon_id=:pigeon
            AND race_id=:race AND purpose='clocking' AND revoked_at IS NULL
            AND (expires_at IS NULL OR expires_at>clock_timestamp()) FOR SHARE"""),
            {"hash": hashed, "pigeon": entry["pigeon_id"], "race": entry["race_id"]}).scalar_one_or_none()
        if qr is None:
            raise HTTPException(401, "Invalid or expired clocking token")
        check_entry_membership(db, payload.entry_id)
        if now <= entry["actual_release_at"]:
            raise HTTPException(409, "Race has not been released")
        require_open_clocking(entry["scheduled_end_at"], now)
        pending = db.execute(text("""SELECT count(*) FROM qr_scan_claims
            WHERE entry_id=:entry AND status='pending' AND confirm_by>=:now"""),
            {"entry": payload.entry_id, "now": now}).scalar_one()
        if pending >= MAX_PENDING_PER_ENTRY:
            raise HTTPException(429, "Too many unconfirmed scans for this entry. Sign in to confirm them.")
        row = db.execute(text("""
            INSERT INTO qr_scan_claims(scan_id,entry_id,qr_token_id,capture_source,received_at,confirm_by)
            VALUES (:scan,:entry,:qr,:source,:now,:confirm_by)
            RETURNING id,entry_id,received_at,confirm_by,status,event_id
        """), {"scan": payload.scan_id, "entry": payload.entry_id, "qr": qr,
               "source": payload.capture_source, "now": now, "confirm_by": now + CONFIRM_WINDOW}).mappings().one()
    return {**claim_view(row, now), "duplicate_request": False,
            "confirm_window_minutes": int(CONFIRM_WINDOW.total_seconds() // 60),
            "note": "Arrival time recorded. Sign in and confirm it within the time limit or it will not count."}


@router.post("/{claim_id}/confirm")
def confirm_claim(claim_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    """The entry's owner confirms a scan; the arrival keeps the scan's receipt time."""
    if actor["role_code"] not in QR_ROLES:
        raise HTTPException(403, "Guest or member account required")
    consume("qr_confirm_account", actor["id"], 120)
    entry_id = db.execute(text("SELECT entry_id FROM qr_scan_claims WHERE id=:id"),
                          {"id": claim_id}).scalar_one_or_none()
    db.rollback()
    if entry_id is None:
        raise HTTPException(404, "Scan not found")
    with db.begin():
        lock_qr_race(db, entry_id)
        claim = db.execute(text("""
            SELECT c.*,l.user_id AS owner_id,r.status AS race_status
            FROM qr_scan_claims c JOIN race_entries e ON e.id=c.entry_id
            JOIN lofts l ON l.id=e.loft_id JOIN races r ON r.id=e.race_id
            WHERE c.id=:id FOR UPDATE OF c
        """), {"id": claim_id}).mappings().one()
        if claim["owner_id"] != actor["id"]:
            raise HTTPException(403, "This scan belongs to another account's entry")
        now = transaction_time(db)
        if claim["status"] == "confirmed":
            return {**claim_view(claim, now), "duplicate_request": True}
        if now > claim["confirm_by"]:
            raise HTTPException(409, "This scan was not confirmed in time and does not count")
        if claim["race_status"] in ("finalized", "cancelled"):
            raise HTTPException(409, "The race is no longer accepting arrivals")
        check_entry_membership(db, entry_id)
        event_id = uuid4()
        delay = (now - claim["received_at"]).total_seconds()
        metadata = {"capture_source": claim["capture_source"], "capture_mode": "operator",
                    "timestamp_trusted": False, "scan_first": True, "claim_id": str(claim_id),
                    "confirmation_delay_seconds": round(delay, 3),
                    "client_queued_at": None, "device_recorded_at": None}
        try:
            # recorded_at and received_at are both the scan's receipt time.
            db.execute(text("""INSERT INTO clocking_events(id,entry_id,method,qr_token_id,submitted_by,
                    idempotency_key,recorded_at,received_at,status,metadata)
                VALUES (:id,:entry,'QR',:qr,:actor,:key,:at,:at,'pending',CAST(:meta AS jsonb))"""),
                {"id": event_id, "entry": entry_id, "qr": claim["qr_token_id"], "actor": actor["id"],
                 "key": str(claim["scan_id"]), "at": claim["received_at"], "meta": json.dumps(metadata)})
        except IntegrityError as exc:
            raise HTTPException(409, "Scan identifier already used") from exc
        row = db.execute(text("""UPDATE qr_scan_claims SET status='confirmed',confirmed_at=:now,
                confirmed_by=:actor,event_id=:event WHERE id=:id
            RETURNING id,entry_id,received_at,confirm_by,status,event_id"""),
            {"now": now, "actor": actor["id"], "event": event_id, "id": claim_id}).mappings().one()
    return {**claim_view(row, now), "duplicate_request": False,
            "confirmation_delay_seconds": round(delay, 3),
            "note": "Arrival confirmed with the time of the scan. It still needs club review."}


@router.get("/pending")
def my_pending_claims(actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Unconfirmed scans of the signed-in owner's entries, including ones made on other devices."""
    if actor["role_code"] not in QR_ROLES:
        raise HTTPException(403, "Guest or member account required")
    rows = db.execute(text("""
        SELECT c.id,c.entry_id,c.received_at,c.confirm_by,c.status,c.event_id,c.capture_source,
               r.name AS race_name,p.official_ring_number,now() AS server_now
        FROM qr_scan_claims c JOIN race_entries e ON e.id=c.entry_id
        JOIN lofts l ON l.id=e.loft_id JOIN races r ON r.id=e.race_id JOIN pigeons p ON p.id=e.pigeon_id
        WHERE l.user_id=:actor AND c.status='pending' AND c.confirm_by>now()
        ORDER BY c.received_at LIMIT 100
    """), {"actor": actor["id"]}).mappings().all()
    return [{**claim_view(row, row["server_now"]), "race_name": row["race_name"],
             "official_ring_number": row["official_ring_number"],
             "capture_source": row["capture_source"]} for row in rows]


@router.get("/race/{race_id}")
def race_claims(race_id: UUID, actor: dict = Depends(require_race_admin), db: Session = Depends(get_db)):
    """Administrators see every scan made before sign-in, confirmed or not."""
    rows = db.execute(text("""
        SELECT c.id,c.entry_id,c.received_at,c.confirm_by,c.status,c.event_id,c.capture_source,
               c.confirmed_at,p.official_ring_number,u.full_name AS owner_name,now() AS server_now
        FROM qr_scan_claims c JOIN race_entries e ON e.id=c.entry_id JOIN pigeons p ON p.id=e.pigeon_id
        JOIN lofts l ON l.id=e.loft_id JOIN users u ON u.id=l.user_id
        WHERE e.race_id=:race ORDER BY c.received_at DESC LIMIT 500
    """), {"race": race_id}).mappings().all()
    return [{**claim_view(row, row["server_now"]), "confirmed_at": row["confirmed_at"],
             "official_ring_number": row["official_ring_number"], "owner_name": row["owner_name"],
             "capture_source": row["capture_source"]} for row in rows]
