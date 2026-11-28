"""Password authentication and short-lived signed bearer tokens."""
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID
import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session
from .database import get_db

hasher = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"
ACCESS_TOKEN_LIFETIME = timedelta(minutes=30)
# Absolute limit from the original password sign-in; refresh cannot extend it.
SESSION_MAX_AGE = timedelta(hours=12)

def hash_password(password: str) -> str:
    return hasher.hash(password)

def verify_password(password: str, encoded: str) -> bool:
    try:
        return hasher.verify(password, encoded)
    except (ValueError, TypeError):
        return False

def signing_key() -> str:
    key = os.getenv("JWT_SECRET_KEY", "")
    if len(key) < 48 or key.startswith("REPLACE"):
        raise HTTPException(503, "JWT_SECRET_KEY must be set to a strong random value (48+ characters)")
    return key

def token_expiry(now: datetime, auth_time: datetime) -> datetime:
    """A token never outlives the absolute session limit."""
    return min(now + ACCESS_TOKEN_LIFETIME, auth_time + SESSION_MAX_AGE)


def issue_session(user_id: UUID, session_version: int = 0,
                  auth_time: datetime | None = None) -> dict:
    """Signed bearer token plus the client-facing lifetime in whole seconds."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    auth_time = (auth_time or now).replace(microsecond=0)
    expires = token_expiry(now, auth_time)
    token = jwt.encode({"sub": str(user_id), "iat": now, "exp": expires, "iss": "dove-racing",
                        "sv": session_version, "auth_time": int(auth_time.timestamp())},
                       signing_key(), algorithm=ALGORITHM)
    return {"access_token": token, "token_type": "bearer",
            "expires_in": int((expires - now).total_seconds())}


def issue_token(user_id: UUID, session_version: int = 0) -> str:
    return issue_session(user_id, session_version)["access_token"]


def refreshable_auth_time(claim, now: datetime) -> datetime:
    """Validate the original sign-in time carried by a token being refreshed."""
    if type(claim) is not int:
        raise HTTPException(401, "Sign in again to continue")
    started = datetime.fromtimestamp(claim, timezone.utc)
    if started > now + timedelta(minutes=1):
        raise HTTPException(401, "Sign in again to continue")
    if now - started >= SESSION_MAX_AGE - timedelta(minutes=1):
        raise HTTPException(401, "Your 12-hour session has ended. Sign in again")
    return started

def require_bearer(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> HTTPAuthorizationCredentials:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Bearer token required")
    return credentials

def current_user(credentials: HTTPAuthorizationCredentials = Depends(require_bearer),
                 db: Session = Depends(get_db)) -> dict:
    try:
        claims = jwt.decode(credentials.credentials, signing_key(), algorithms=[ALGORITHM],
                            issuer="dove-racing", options={"require": ["sub", "exp", "iat", "iss", "sv"]})
        user_id = UUID(claims["sub"])
        if type(claims["sv"]) is not int or claims["sv"] < 0:
            raise ValueError("Invalid session version")
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(401, "Invalid or expired token") from exc
    row = db.execute(text("SELECT id,role_code,status,full_name,email,session_version FROM users WHERE id=:id"),
                     {"id": user_id}).mappings().first()
    if not row or row["status"] != "active":
        raise HTTPException(401, "Account inactive or unavailable")
    if claims["sv"] != row["session_version"]:
        raise HTTPException(401, "Session revoked. Sign in again")
    result = dict(row)
    # Tokens issued before refresh support lack this claim and cannot be refreshed.
    result["token_auth_time"] = claims.get("auth_time")
    db.rollback()  # close read-only implicit transaction before write endpoints begin
    return result

def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role_code"] not in ("chairman", "president"):
        raise HTTPException(403, "Administrator role required")
    return user
