"""Club rings, self-service pigeon registration and race entry requests.

- Club administrators create batches of rings. Each ring gets a printable QR label
  whose secret code is shown once; only its hash is stored. Lost labels are
  re-issued with a new code. RFID chips are linked to rings at the club.
- Members and guests scan a ring's label to request a pigeon registration on their
  loft, and request entry of their pigeons into open races.
- A club administrator approves or rejects every request, with a reason when
  rejecting. Approval uses the same rules as administrator registration.
"""
import base64
import hashlib
import io
import json
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import current_user, require_admin
from ..club_access import check_race_admin, managed_club
from ..database import get_db
from ..rate_limits import consume
from ..schemas import EntryCreate
from .entries import create_entry

router = APIRouter(tags=["rings-and-registration"])

OWNER_ROLES = ("member", "guest")
MAX_BATCH = 100


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def ring_label(ring_number: str, code: str) -> dict:
    """QR payload and PNG for a printable ring label (returned once)."""
    import qrcode
    payload = json.dumps({"version": 1, "type": "ring", "ring": ring_number, "code": code}, separators=(",", ":"))
    image = qrcode.make(payload, box_size=6, border=2)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return {"qr_payload": payload, "qr_png_base64": base64.b64encode(output.getvalue()).decode("ascii")}


def audit(db: Session, actor_id, action: str, entity: str, entity_id) -> None:
    db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
        VALUES (:actor,:action,:entity,:id)"""), {"actor": actor_id, "action": action, "entity": entity, "id": entity_id})


def require_owner(actor: dict = Depends(current_user)) -> dict:
    if actor["role_code"] not in OWNER_ROLES:
        raise HTTPException(403, "Member or guest account required")
    return actor


class RingBatch(BaseModel):
    club_id: UUID | None = None
    prefix: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._/-]*$")
    start: int = Field(ge=0, le=99_999_999)
    count: int = Field(ge=1, le=MAX_BATCH)
    digits: int = Field(default=4, ge=1, le=8)


class ChipLink(BaseModel):
    uid: str = Field(min_length=1, max_length=200)

    @field_validator("uid")
    @classmethod
    def exact(cls, value):
        if not value.isprintable() or value != value.strip():
            raise ValueError("Use the exact normalized, printable chip identifier")
        return value


class LabelCode(BaseModel):
    code: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class PigeonRegistration(LabelCode):
    pigeon_name: str | None = Field(default=None, max_length=200)


class EntryRequest(BaseModel):
    race_id: UUID
    pigeon_id: UUID
    expected_method: Literal["QR", "RFID"]


class Decision(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


# ---------------------------------------------------------------- club rings (admin)

@router.post("/rings/batches", status_code=201)
def create_ring_batch(payload: RingBatch, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    numbers = [f"{payload.prefix}{payload.start + i:0{payload.digits}d}" for i in range(payload.count)]
    created = []
    try:
        with db.begin():
            club = managed_club(db, actor, payload.club_id)
            for number in numbers:
                code = secrets.token_urlsafe(24)
                ring_id = db.execute(text("""INSERT INTO club_rings(club_id,ring_number,code_hash,created_by)
                    VALUES (:club,:number,:hash,:actor) RETURNING id"""),
                    {"club": club, "number": number, "hash": code_hash(code), "actor": actor["id"]}).scalar_one()
                created.append({"id": ring_id, "ring_number": number, **ring_label(number, code)})
            audit(db, actor["id"], "rings.batch_created", "club", club)
    except IntegrityError as exc:
        raise HTTPException(409, "One or more ring numbers already exist") from exc
    return {"rings": created, "warning": "Print these labels now. Label codes are shown only once."}


@router.get("/rings")
def list_rings(status: str | None = None, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT r.id,r.ring_number,r.status,r.rfid_uid,r.created_at,p.official_ring_number AS pigeon_ring,
               u.full_name AS owner_name
        FROM club_rings r JOIN club_memberships a ON a.club_id=r.club_id AND a.user_id=:actor AND a.club_role='admin'
        LEFT JOIN pigeons p ON p.id=r.pigeon_id LEFT JOIN lofts l ON l.id=p.loft_id LEFT JOIN users u ON u.id=l.user_id
        WHERE CAST(:status AS text) IS NULL OR r.status=:status
        ORDER BY r.ring_number LIMIT 2000
    """), {"actor": actor["id"], "status": status}).mappings().all()
    return [dict(row) for row in rows]


def admin_ring(db: Session, actor: dict, ring_id: UUID) -> dict:
    ring = db.execute(text("SELECT * FROM club_rings WHERE id=:id FOR UPDATE"), {"id": ring_id}).mappings().first()
    if ring is None:
        raise HTTPException(404, "Ring not found")
    managed_club(db, actor, ring["club_id"])
    return dict(ring)


@router.post("/rings/{ring_id}/label")
def reissue_label(ring_id: UUID, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Lost or damaged label: issue a new code; the old label stops working."""
    code = secrets.token_urlsafe(24)
    with db.begin():
        ring = admin_ring(db, actor, ring_id)
        if ring["status"] == "retired":
            raise HTTPException(409, "Retired rings cannot get new labels")
        db.execute(text("UPDATE club_rings SET code_hash=:hash WHERE id=:id"), {"hash": code_hash(code), "id": ring_id})
        audit(db, actor["id"], "ring.label_reissued", "ring", ring_id)
    return {"id": ring_id, "ring_number": ring["ring_number"], **ring_label(ring["ring_number"], code)}


@router.put("/rings/{ring_id}/rfid")
def link_chip(ring_id: UUID, payload: ChipLink, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        with db.begin():
            ring = admin_ring(db, actor, ring_id)
            if ring["status"] not in ("available", "requested"):
                raise HTTPException(409, "Link the chip before the ring is assigned to a pigeon")
            db.execute(text("UPDATE club_rings SET rfid_uid=:uid WHERE id=:id"), {"uid": payload.uid, "id": ring_id})
            audit(db, actor["id"], "ring.chip_linked", "ring", ring_id)
    except IntegrityError as exc:
        raise HTTPException(409, "This chip is already linked to another ring") from exc
    return {"id": ring_id, "rfid_uid": payload.uid}


@router.post("/rings/lookup")
def lookup_ring(payload: LabelCode, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Find a ring by scanning its label, e.g. before linking its chip."""
    ring = db.execute(text("""SELECT r.id,r.ring_number,r.status,r.rfid_uid,r.club_id FROM club_rings r
        WHERE r.code_hash=:hash"""), {"hash": code_hash(payload.code)}).mappings().first()
    if ring is None:
        raise HTTPException(404, "Unknown or replaced ring label")
    managed_club(db, actor, ring["club_id"])
    return {key: ring[key] for key in ("id", "ring_number", "status", "rfid_uid")}


# ---------------------------------------------------------------- members and guests

def owner_loft(db: Session, actor: dict) -> dict:
    loft = db.execute(text("SELECT id,verified_at FROM lofts WHERE user_id=:id"), {"id": actor["id"]}).mappings().first()
    if loft is None:
        raise HTTPException(409, "Your club must record your loft location before you can register pigeons")
    return dict(loft)


@router.post("/member/rings/register", status_code=201)
def request_pigeon_registration(payload: PigeonRegistration, actor: dict = Depends(require_owner),
                                db: Session = Depends(get_db)):
    consume("ring_register_account", actor["id"], 30)
    request_id = uuid4()
    try:
        with db.begin():
            ring = db.execute(text("SELECT id,club_id,ring_number,status FROM club_rings WHERE code_hash=:hash FOR UPDATE"),
                              {"hash": code_hash(payload.code)}).mappings().first()
            if ring is None:
                raise HTTPException(404, "Unknown or replaced ring label")
            member = db.execute(text("""SELECT EXISTS(SELECT 1 FROM club_memberships
                WHERE club_id=:club AND user_id=:actor AND club_role IN ('member','guest'))"""),
                {"club": ring["club_id"], "actor": actor["id"]}).scalar()
            if not member:
                raise HTTPException(403, "This ring belongs to a club you are not part of")
            if ring["status"] != "available":
                raise HTTPException(409, "This ring is already registered or awaiting approval")
            loft = owner_loft(db, actor)
            db.execute(text("""INSERT INTO pigeon_registration_requests(id,ring_id,user_id,loft_id,pigeon_name)
                VALUES (:id,:ring,:user,:loft,:name)"""),
                {"id": request_id, "ring": ring["id"], "user": actor["id"], "loft": loft["id"],
                 "name": (payload.pigeon_name or "").strip() or None})
            db.execute(text("UPDATE club_rings SET status='requested' WHERE id=:id"), {"id": ring["id"]})
            audit(db, actor["id"], "pigeon_registration.requested", "ring", ring["id"])
    except IntegrityError as exc:
        raise HTTPException(409, "This ring is already awaiting approval") from exc
    return {"id": request_id, "ring_number": ring["ring_number"], "status": "pending",
            "loft_verified": loft["verified_at"] is not None}


@router.get("/member/pigeons")
def my_pigeons(actor: dict = Depends(require_owner), db: Session = Depends(get_db)):
    """The signed-in owner's pigeons (members and guests)."""
    rows = db.execute(text("""
        SELECT p.id,p.official_ring_number,p.name,p.status,
               EXISTS(SELECT 1 FROM rfid_rings rr WHERE rr.pigeon_id=p.id AND rr.revoked_at IS NULL) AS has_active_rfid
        FROM pigeons p JOIN lofts l ON l.id=p.loft_id WHERE l.user_id=:actor
        ORDER BY p.official_ring_number LIMIT 500
    """), {"actor": actor["id"]}).mappings().all()
    return [dict(row) for row in rows]


@router.get("/member/open-races")
def open_races_for_me(actor: dict = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT r.id,r.name,r.scheduled_release_at,r.scheduled_end_at FROM races r
        JOIN club_memberships m ON m.club_id=r.club_id AND m.user_id=:actor AND m.club_role IN ('member','guest')
        WHERE r.status='open' ORDER BY r.scheduled_release_at NULLS LAST LIMIT 100
    """), {"actor": actor["id"]}).mappings().all()
    return [dict(row) for row in rows]


@router.post("/member/entry-requests", status_code=201)
def request_race_entry(payload: EntryRequest, actor: dict = Depends(require_owner), db: Session = Depends(get_db)):
    consume("entry_request_account", actor["id"], 60)
    if payload.expected_method == "RFID" and actor["role_code"] == "guest":
        raise HTTPException(422, "Guests clock with QR")
    request_id = uuid4()
    try:
        with db.begin():
            pigeon = db.execute(text("""SELECT p.id,p.status FROM pigeons p JOIN lofts l ON l.id=p.loft_id
                WHERE p.id=:id AND l.user_id=:actor"""), {"id": payload.pigeon_id, "actor": actor["id"]}).mappings().first()
            if pigeon is None:
                raise HTTPException(404, "Pigeon not found among your pigeons")
            if pigeon["status"] != "active":
                raise HTTPException(422, "Only active pigeons can race")
            race = db.execute(text("""SELECT r.status FROM races r JOIN club_memberships m ON m.club_id=r.club_id
                WHERE r.id=:race AND m.user_id=:actor AND m.club_role IN ('member','guest')"""),
                {"race": payload.race_id, "actor": actor["id"]}).mappings().first()
            if race is None:
                raise HTTPException(404, "Race not found")
            if race["status"] != "open":
                raise HTTPException(409, "Registration is not open for this race")
            entered = db.execute(text("SELECT EXISTS(SELECT 1 FROM race_entries WHERE race_id=:race AND pigeon_id=:pigeon)"),
                                 {"race": payload.race_id, "pigeon": payload.pigeon_id}).scalar()
            if entered:
                raise HTTPException(409, "This pigeon is already entered in the race")
            db.execute(text("""INSERT INTO race_entry_requests(id,race_id,pigeon_id,user_id,expected_method)
                VALUES (:id,:race,:pigeon,:user,:method)"""),
                {"id": request_id, "race": payload.race_id, "pigeon": payload.pigeon_id,
                 "user": actor["id"], "method": payload.expected_method})
            audit(db, actor["id"], "race_entry.requested", "race", payload.race_id)
    except IntegrityError as exc:
        raise HTTPException(409, "An entry request for this pigeon is already waiting") from exc
    return {"id": request_id, "status": "pending"}


@router.get("/member/registrations")
def my_requests(actor: dict = Depends(require_owner), db: Session = Depends(get_db)):
    pigeons = db.execute(text("""
        SELECT q.id,q.status,q.requested_at,q.decided_at,q.decision_reason,q.pigeon_name,r.ring_number
        FROM pigeon_registration_requests q JOIN club_rings r ON r.id=q.ring_id
        WHERE q.user_id=:actor ORDER BY q.requested_at DESC LIMIT 200
    """), {"actor": actor["id"]}).mappings().all()
    entries = db.execute(text("""
        SELECT q.id,q.status,q.requested_at,q.decided_at,q.decision_reason,q.expected_method,
               ra.name AS race_name,p.official_ring_number
        FROM race_entry_requests q JOIN races ra ON ra.id=q.race_id JOIN pigeons p ON p.id=q.pigeon_id
        WHERE q.user_id=:actor ORDER BY q.requested_at DESC LIMIT 200
    """), {"actor": actor["id"]}).mappings().all()
    return {"pigeon_registrations": [dict(row) for row in pigeons],
            "entry_requests": [dict(row) for row in entries]}


@router.post("/member/entry-requests/{request_id}/cancel")
def cancel_entry_request(request_id: UUID, actor: dict = Depends(require_owner), db: Session = Depends(get_db)):
    with db.begin():
        updated = db.execute(text("""UPDATE race_entry_requests SET status='cancelled',decided_at=now()
            WHERE id=:id AND user_id=:actor AND status='pending' RETURNING id"""),
            {"id": request_id, "actor": actor["id"]}).scalar_one_or_none()
    if updated is None:
        raise HTTPException(404, "No pending request found")
    return {"id": request_id, "status": "cancelled"}


# ---------------------------------------------------------------- approval queue (admin)

@router.get("/registration-requests")
def pending_requests(actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    pigeons = db.execute(text("""
        SELECT q.id,q.requested_at,q.pigeon_name,r.ring_number,r.rfid_uid,u.full_name AS owner_name,
               l.name AS loft_name,l.verified_at IS NOT NULL AS loft_verified
        FROM pigeon_registration_requests q JOIN club_rings r ON r.id=q.ring_id
        JOIN club_memberships a ON a.club_id=r.club_id AND a.user_id=:actor AND a.club_role='admin'
        JOIN users u ON u.id=q.user_id JOIN lofts l ON l.id=q.loft_id
        WHERE q.status='pending' ORDER BY q.requested_at LIMIT 500
    """), {"actor": actor["id"]}).mappings().all()
    entries = db.execute(text("""
        SELECT q.id,q.requested_at,q.expected_method,ra.id AS race_id,ra.name AS race_name,
               p.official_ring_number,u.full_name AS owner_name,u.role_code AS owner_role
        FROM race_entry_requests q JOIN races ra ON ra.id=q.race_id
        JOIN club_memberships a ON a.club_id=ra.club_id AND a.user_id=:actor AND a.club_role='admin'
        JOIN pigeons p ON p.id=q.pigeon_id JOIN users u ON u.id=q.user_id
        WHERE q.status='pending' ORDER BY q.requested_at LIMIT 500
    """), {"actor": actor["id"]}).mappings().all()
    return {"pigeon_registrations": [dict(row) for row in pigeons], "entry_requests": [dict(row) for row in entries]}


def pending_pigeon_request(db: Session, actor: dict, request_id: UUID) -> dict:
    request = db.execute(text("""SELECT q.*,r.club_id,r.ring_number,r.rfid_uid,r.status AS ring_status
        FROM pigeon_registration_requests q JOIN club_rings r ON r.id=q.ring_id
        WHERE q.id=:id FOR UPDATE OF q,r"""), {"id": request_id}).mappings().first()
    if request is None:
        raise HTTPException(404, "Request not found")
    managed_club(db, actor, request["club_id"])
    if request["status"] != "pending":
        raise HTTPException(409, "This request has already been decided")
    return dict(request)


@router.post("/registration-requests/pigeons/{request_id}/approve")
def approve_pigeon(request_id: UUID, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    pigeon_id = uuid4()
    try:
        with db.begin():
            request = pending_pigeon_request(db, actor, request_id)
            loft = db.execute(text("SELECT verified_at FROM lofts WHERE id=:id"), {"id": request["loft_id"]}).mappings().one()
            if loft["verified_at"] is None:
                raise HTTPException(409, "Verify the owner's loft location before approving pigeons")
            db.execute(text("""INSERT INTO pigeons(id,loft_id,official_ring_number,name,status)
                VALUES (:id,:loft,:ring,:name,'active')"""),
                {"id": pigeon_id, "loft": request["loft_id"], "ring": request["ring_number"], "name": request["pigeon_name"]})
            if request["rfid_uid"]:
                db.execute(text("INSERT INTO rfid_rings(pigeon_id,uid) VALUES (:pigeon,:uid)"),
                           {"pigeon": pigeon_id, "uid": request["rfid_uid"]})
            db.execute(text("UPDATE club_rings SET status='assigned',pigeon_id=:pigeon WHERE id=:id"),
                       {"pigeon": pigeon_id, "id": request["ring_id"]})
            db.execute(text("""UPDATE pigeon_registration_requests SET status='approved',decided_at=now(),
                decided_by=:actor,pigeon_id=:pigeon WHERE id=:id"""), {"actor": actor["id"], "pigeon": pigeon_id, "id": request_id})
            audit(db, actor["id"], "pigeon_registration.approved", "pigeon", pigeon_id)
    except IntegrityError as exc:
        raise HTTPException(409, "The ring number or chip is already registered to another pigeon") from exc
    return {"id": request_id, "status": "approved", "pigeon_id": pigeon_id}


@router.post("/registration-requests/pigeons/{request_id}/reject")
def reject_pigeon(request_id: UUID, payload: Decision, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    if not payload.reason or len(payload.reason.strip()) < 4:
        raise HTTPException(422, "Give the owner a reason")
    with db.begin():
        request = pending_pigeon_request(db, actor, request_id)
        db.execute(text("""UPDATE pigeon_registration_requests SET status='rejected',decided_at=now(),
            decided_by=:actor,decision_reason=:reason WHERE id=:id"""),
            {"actor": actor["id"], "reason": payload.reason.strip(), "id": request_id})
        db.execute(text("UPDATE club_rings SET status='available' WHERE id=:id AND status='requested'"), {"id": request["ring_id"]})
        audit(db, actor["id"], "pigeon_registration.rejected", "ring", request["ring_id"])
    return {"id": request_id, "status": "rejected"}


def pending_entry_request(db: Session, actor: dict, request_id: UUID) -> dict:
    request = db.execute(text("SELECT * FROM race_entry_requests WHERE id=:id FOR UPDATE"), {"id": request_id}).mappings().first()
    if request is None:
        raise HTTPException(404, "Request not found")
    check_race_admin(db, actor, request["race_id"])
    if request["status"] != "pending":
        raise HTTPException(409, "This request has already been decided")
    return dict(request)


@router.post("/registration-requests/entries/{request_id}/approve")
def approve_entry(request_id: UUID, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    with db.begin():
        request = pending_entry_request(db, actor, request_id)
        entry = create_entry(db, request["race_id"], EntryCreate(pigeon_id=request["pigeon_id"],
                             expected_method=request["expected_method"]), actor)
        db.execute(text("""UPDATE race_entry_requests SET status='approved',decided_at=now(),decided_by=:actor,
            entry_id=:entry WHERE id=:id"""), {"actor": actor["id"], "entry": entry["id"], "id": request_id})
    return {"id": request_id, "status": "approved", "entry": entry}


@router.post("/registration-requests/entries/{request_id}/reject")
def reject_entry(request_id: UUID, payload: Decision, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    if not payload.reason or len(payload.reason.strip()) < 4:
        raise HTTPException(422, "Give the owner a reason")
    with db.begin():
        pending_entry_request(db, actor, request_id)
        db.execute(text("""UPDATE race_entry_requests SET status='rejected',decided_at=now(),decided_by=:actor,
            decision_reason=:reason WHERE id=:id"""), {"actor": actor["id"], "reason": payload.reason.strip(), "id": request_id})
        audit(db, actor["id"], "race_entry.rejected", "race_entry_request", request_id)
    return {"id": request_id, "status": "rejected"}
