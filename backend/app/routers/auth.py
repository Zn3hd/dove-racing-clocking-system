"""Login for existing accounts. Self-registration (routers/join_requests.py) needs club approval."""
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from ..auth import current_user, issue_session, refreshable_auth_time, verify_password, hash_password
from ..database import get_db
from ..rate_limits import consume, login_ip

router = APIRouter(prefix="/auth", tags=["authentication"])

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login", dependencies=[Depends(login_ip)])
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    consume('login_account', payload.email.strip().lower(), 10)
    row = db.execute(text("""SELECT id,password_hash,status,session_version FROM users
        WHERE lower(email)=lower(:email)"""), {"email": payload.email.strip()}).mappings().first()
    # Avoid revealing whether an email address exists: only the right password learns more.
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    if row["status"] != "active":
        request = db.execute(text("""SELECT status, decision_reason FROM join_requests WHERE user_id=:id"""),
                             {"id": row["id"]}).mappings().first()
        if request and request["status"] == "pending":
            raise HTTPException(403, "Your request to join the club is waiting for the chairman's approval.")
        if request and request["status"] == "declined":
            raise HTTPException(403, "Your request to join the club was declined: " + request["decision_reason"])
        raise HTTPException(401, "Invalid email or password")
    return issue_session(row["id"], row["session_version"])


@router.post("/refresh")
def refresh(user: dict = Depends(current_user)):
    """Re-issue a short-lived token without extending the 12-hour sign-in limit.

    current_user has already rejected expired, revoked (session version) and
    inactive accounts, so only the absolute session age is checked here.
    """
    consume('token_refresh_account', user['id'], 30)
    started = refreshable_auth_time(user.get("token_auth_time"), datetime.now(timezone.utc))
    return issue_session(user["id"], user["session_version"], started)


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {"id": user["id"], "role": user["role_code"],
            "full_name": user["full_name"], "email": user["email"]}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=256)

@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: dict = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Change the signed-in user's password after verifying the current password."""
    # Lock the account row so concurrent changes cannot overwrite one another.
    row = db.execute(
        text("SELECT password_hash FROM users WHERE id=:id AND status='active' FOR UPDATE"),
        {"id": user["id"]},
    ).mappings().first()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        db.rollback()
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    if payload.current_password == payload.new_password:
        db.rollback()
        raise HTTPException(status_code=422, detail="New password must differ from current password")
    db.execute(
        text("UPDATE users SET password_hash=:password_hash,session_version=session_version+1 WHERE id=:id"),
        {"password_hash": hash_password(payload.new_password), "id": user["id"]},
    )
    db.commit()
    return {"message": "Password changed successfully"}
