"""Member self-registration: ask to join a club, then the club's chairman approves or declines.

The new account is created with status 'pending' and cannot sign in until approved. Nothing is
auto-approved; every decision is written to audit_logs. See docs/adr/0008.
"""
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import hash_password, require_admin
from ..club_access import managed_club
from ..database import get_db
from ..rate_limits import client_address, consume

router = APIRouter(tags=["join-requests"])


class Registration(BaseModel):
    club_id: UUID
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=250, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone: str | None = Field(default=None, max_length=40)
    password: str = Field(min_length=12, max_length=256)
    loft_name: str = Field(min_length=1, max_length=200)
    loft_address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    message: str | None = Field(default=None, max_length=500)

    @field_validator("full_name", "email", "loft_name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank")
        return value

    @field_validator("phone", "loft_address", "message")
    @classmethod
    def optional_text(cls, value):
        return (value.strip() or None) if value is not None else None

    @model_validator(mode="after")
    def coordinates_together(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both latitude and longitude, or neither")
        return self


class Approval(BaseModel):
    role: Literal["member", "guest"] = "member"


class Decline(BaseModel):
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("reason")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Reason must not be blank")
        return value.strip()


@router.get("/auth/register/clubs")
def clubs_open_for_registration(db: Session = Depends(get_db)):
    """Public list of clubs a person can ask to join (names only)."""
    rows = db.execute(text("SELECT id, name FROM clubs ORDER BY name LIMIT 200")).mappings().all()
    return [dict(row) for row in rows]


@router.post("/auth/register", status_code=202)
def register(payload: Registration, request: Request, db: Session = Depends(get_db)):
    consume("register_ip", client_address(request), 5)
    consume("register_account", payload.email.lower(), 3)
    user_id, request_id = uuid4(), uuid4()
    try:
        with db.begin():
            if not db.execute(text("SELECT EXISTS(SELECT 1 FROM clubs WHERE id=:id)"),
                              {"id": payload.club_id}).scalar():
                raise HTTPException(404, "Club not found")
            db.execute(text("""INSERT INTO users(id,role_code,full_name,email,phone,password_hash,status)
                VALUES (:id,'member',:name,:email,:phone,:password,'pending')"""),
                {"id": user_id, "name": payload.full_name, "email": payload.email.lower(),
                 "phone": payload.phone, "password": hash_password(payload.password)})
            db.execute(text("""INSERT INTO join_requests(id,user_id,club_id,loft_name,loft_address,latitude,longitude,message)
                VALUES (:id,:user,:club,:loft,:address,:lat,:lon,:message)"""),
                {"id": request_id, "user": user_id, "club": payload.club_id, "loft": payload.loft_name,
                 "address": payload.loft_address, "lat": payload.latitude, "lon": payload.longitude,
                 "message": payload.message})
            db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
                VALUES (:actor,'join_request.created','join_request',:id)"""),
                {"actor": user_id, "id": request_id})
    except IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists. Sign in or ask your club for help.") from exc
    return {"status": "pending",
            "message": "Request sent. You can sign in once your club approves it."}


def request_view(row) -> dict:
    return {key: row[key] for key in ("id", "full_name", "email", "phone", "loft_name", "loft_address",
                                      "latitude", "longitude", "message", "created_at")}


@router.get("/clubs/{club_id}/join-requests")
def pending_requests(club_id: UUID, db: Session = Depends(get_db), actor: dict = Depends(require_admin)):
    managed_club(db, actor, club_id)
    rows = db.execute(text("""
        SELECT j.id, u.full_name, u.email, u.phone, j.loft_name, j.loft_address, j.latitude, j.longitude,
               j.message, j.created_at
        FROM join_requests j JOIN users u ON u.id=j.user_id
        WHERE j.club_id=:club AND j.status='pending' ORDER BY j.created_at LIMIT 200
    """), {"club": club_id}).mappings().all()
    return [request_view(row) for row in rows]


def locked_pending(db: Session, actor: dict, club_id: UUID, request_id: UUID):
    managed_club(db, actor, club_id)
    row = db.execute(text("""SELECT * FROM join_requests WHERE id=:id AND club_id=:club FOR UPDATE"""),
                     {"id": request_id, "club": club_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Join request not found")
    if row["status"] != "pending":
        raise HTTPException(409, "This request has already been decided")
    return row


@router.post("/clubs/{club_id}/join-requests/{request_id}/approve")
def approve(club_id: UUID, request_id: UUID, payload: Approval, db: Session = Depends(get_db),
            actor: dict = Depends(require_admin)):
    db.rollback()
    with db.begin():
        row = locked_pending(db, actor, club_id, request_id)
        db.execute(text("UPDATE users SET status='active', role_code=:role WHERE id=:id AND status='pending'"),
                   {"role": payload.role, "id": row["user_id"]})
        db.execute(text("INSERT INTO club_memberships(club_id,user_id,club_role) VALUES (:club,:user,:role)"),
                   {"club": club_id, "user": row["user_id"], "role": payload.role})
        loft_id = None
        if row["latitude"] is not None:
            # The loft is created unverified; the club still verifies its location before racing.
            loft_id = uuid4()
            db.execute(text("""INSERT INTO lofts(id,user_id,name,address,latitude,longitude,coordinate_source)
                VALUES (:id,:user,:name,:address,:lat,:lon,'manual')"""),
                {"id": loft_id, "user": row["user_id"], "name": row["loft_name"], "address": row["loft_address"],
                 "lat": row["latitude"], "lon": row["longitude"]})
        db.execute(text("""UPDATE join_requests SET status='approved', approved_role=:role, decided_by=:actor,
            decided_at=now() WHERE id=:id"""), {"role": payload.role, "actor": actor["id"], "id": request_id})
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'join_request.approved','join_request',:id)"""), {"actor": actor["id"], "id": request_id})
    return {"id": request_id, "status": "approved", "role": payload.role, "user_id": row["user_id"],
            "loft_id": loft_id}


@router.post("/clubs/{club_id}/join-requests/{request_id}/decline")
def decline(club_id: UUID, request_id: UUID, payload: Decline, db: Session = Depends(get_db),
            actor: dict = Depends(require_admin)):
    db.rollback()
    with db.begin():
        row = locked_pending(db, actor, club_id, request_id)
        db.execute(text("UPDATE users SET status='inactive' WHERE id=:id AND status='pending'"), {"id": row["user_id"]})
        db.execute(text("""UPDATE join_requests SET status='declined', decision_reason=:reason, decided_by=:actor,
            decided_at=now() WHERE id=:id"""), {"reason": payload.reason, "actor": actor["id"], "id": request_id})
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'join_request.declined','join_request',:id)"""), {"actor": actor["id"], "id": request_id})
    return {"id": request_id, "status": "declined"}
