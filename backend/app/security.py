import base64
import hashlib
import secrets
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from fastapi import Cookie, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, utcnow
from .models import AuditLog, AuthSession, User

hasher = PasswordHasher()
# Verified when an email is unknown, so that login takes the same time either way.
DUMMY_HASH = hasher.hash(secrets.token_hex(8))
bearer = HTTPBearer(auto_error=False)
REFRESH_GRACE = timedelta(seconds=30)
REFRESH_COOKIE = "jarvis_refresh"


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _fernet() -> Fernet:
    s = get_settings()
    material = s.encryption_key or "encryption:" + s.secret_key
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


def sign(purpose: str, claims: dict, minutes: int) -> str:
    payload = {**claims, "aud": purpose, "exp": utcnow() + timedelta(minutes=minutes)}
    return jwt.encode(payload, get_settings().secret_key, algorithm="HS256")


def unsign(purpose: str, token: str) -> dict:
    return jwt.decode(
        token,
        get_settings().secret_key,
        algorithms=["HS256"],
        audience=purpose,
        options={"require": ["exp", "aud"]},
    )


def access_token(session: AuthSession) -> str:
    return sign(
        "access", {"sub": session.user_id, "sid": session.id}, get_settings().access_token_minutes
    )


def open_session(db: Session, user: User, device: str) -> tuple[AuthSession, str]:
    token = secrets.token_urlsafe(48)
    session = AuthSession(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=utcnow() + timedelta(days=get_settings().refresh_token_days),
        device=device[:120],
    )
    db.add(session)
    user.last_seen_at = utcnow()
    db.commit()
    return session, token


def rotate_session(db: Session, token: str) -> tuple[AuthSession, str]:
    """Swap a refresh token for a new one. Replaying an old token ends the whole session."""
    hashed = hash_token(token)
    now = utcnow()
    session = (
        db.query(AuthSession).filter(AuthSession.token_hash == hashed).with_for_update().first()
    )
    if not session:
        session = db.query(AuthSession).filter(AuthSession.previous_hash == hashed).first()
        # Two browser tabs can refresh at once, so the previous token stays valid briefly.
        if session and now - session.rotated_at > REFRESH_GRACE:
            audit(db, session.user_id, "session.reuse_detected")
            db.delete(session)
            db.commit()
            session = None
    if not session or session.expires_at < now:
        raise HTTPException(401, "Your session has ended. Sign in again.")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise HTTPException(401, "Your session has ended. Sign in again.")
    fresh = secrets.token_urlsafe(48)
    session.previous_hash, session.token_hash = session.token_hash, hash_token(fresh)
    session.rotated_at = now
    session.expires_at = now + timedelta(days=get_settings().refresh_token_days)
    user.last_seen_at = now
    db.commit()
    return session, fresh


def authenticate(db: Session, token: str) -> tuple[User, AuthSession]:
    """Resolve an access token. The session is checked too, so signing out works at once."""
    try:
        claims = unsign("access", token)
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in to continue.") from None
    session = db.get(AuthSession, claims.get("sid", ""))
    user = db.get(User, claims.get("sub", ""))
    if not session or not user or session.user_id != user.id or not user.is_active:
        raise HTTPException(401, "Your session has ended. Sign in again.")
    return user, session


def current_session(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> tuple[User, AuthSession]:
    if not creds:
        raise HTTPException(401, "Sign in to continue.")
    return authenticate(db, creds.credentials)


def current_user(pair: tuple[User, AuthSession] = Depends(current_session)) -> User:
    return pair[0]


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access is required.")
    return user


def refresh_cookie(jarvis_refresh: str | None = Cookie(default=None)) -> str | None:
    return jarvis_refresh


def client_ip(request: Request) -> str:
    header = get_settings().client_ip_header
    if header and request.headers.get(header):
        return request.headers[header].split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def audit(db: Session, user_id: str | None, action: str, detail: str = "") -> None:
    db.add(AuditLog(user_id=user_id, action=action, detail=detail[:300]))


def owned(db: Session, model, record_id: str, user: User):
    """Load a record only if it belongs to the user. Others look the same as missing ones."""
    row = db.query(model).filter(model.id == record_id, model.user_id == user.id).first()
    if row is None:
        raise HTTPException(404, "Not found.")
    return row
