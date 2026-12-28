import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db, utcnow
from ..limits import app_settings, hit, per_ip
from ..models import (
    AssistantSettings,
    AuthSession,
    EmailToken,
    NotificationPreferences,
    Profile,
    User,
)
from ..schemas import (
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    RefreshIn,
    RegisterIn,
    ResetIn,
    SessionOut,
    TokenIn,
    TokenOut,
)
from ..security import (
    DUMMY_HASH,
    REFRESH_COOKIE,
    access_token,
    audit,
    client_ip,
    current_session,
    current_user,
    hash_password,
    hash_token,
    open_session,
    refresh_cookie,
    rotate_session,
    verify_password,
)
from ..services.email import send_email

router = APIRouter(prefix="/api/auth", tags=["Accounts"])


def create_user(db: Session, email: str, password: str, name: str, tz: str = "UTC", role="user"):
    user = User(email=email.lower(), password_hash=hash_password(password), role=role)
    user.profile = Profile(display_name=name, timezone=tz)
    user.assistant = AssistantSettings()
    user.notifications = NotificationPreferences()
    db.add(user)
    db.flush()
    return user


def _is_native(client: str) -> bool:
    return client in ("mobile", "desktop")


def _tokens(response: Response, session: AuthSession, refresh: str, native: bool) -> TokenOut:
    s = get_settings()
    if not native:
        response.set_cookie(
            REFRESH_COOKIE,
            refresh,
            max_age=s.refresh_token_days * 86400,
            httponly=True,
            secure=s.public_url.startswith("https"),
            samesite="strict",
            path="/api/auth",
        )
    return TokenOut(
        access_token=access_token(session),
        expires_in=s.access_token_minutes * 60,
        refresh_token=refresh if native else None,
    )


def _device(request: Request, client: str) -> str:
    agent = request.headers.get("user-agent", "")
    if client == "desktop":
        return "Windows app"
    if client == "mobile":
        return "Mobile app"
    browser = next((b for b in ("Edg", "Firefox", "Chrome", "Safari") if b in agent), "Browser")
    system = next(
        (o for o in ("Windows", "Android", "iPhone", "Mac OS", "Linux") if o in agent), "unknown"
    )
    return f"{browser.replace('Edg', 'Edge')} on {system.replace('Mac OS', 'macOS')}"


def _email_link(db: Session, user: User, purpose: str, hours: int) -> str:
    db.query(EmailToken).filter_by(user_id=user.id, purpose=purpose).delete()
    token = secrets.token_urlsafe(32)
    db.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(token),
            expires_at=utcnow() + timedelta(hours=hours),
        )
    )
    db.commit()
    # In the fragment, so the token never reaches server or proxy logs.
    return f"{get_settings().public_url.rstrip('/')}/{purpose}#token={token}"


def _use_token(db: Session, token: str, purpose: str) -> User:
    row = db.query(EmailToken).filter_by(token_hash=hash_token(token), purpose=purpose).first()
    if not row or row.expires_at < utcnow():
        raise HTTPException(400, "This link is invalid or has expired. Request a new one.")
    user = db.get(User, row.user_id)
    db.delete(row)
    return user


def _send_verification(db: Session, user: User, tasks: BackgroundTasks) -> None:
    link = _email_link(db, user, "verify", 48)
    tasks.add_task(
        send_email,
        user.email,
        "Confirm your email address",
        f"Open this link to confirm your address for JARVIS AI:\n\n{link}\n\n"
        "It works for 48 hours. If you did not create an account, ignore this message.",
    )


@router.post(
    "/register",
    response_model=TokenOut,
    status_code=201,
)
def register(
    data: RegisterIn,
    request: Request,
    response: Response,
    tasks: BackgroundTasks,
    x_client: str = Header(default="web"),
    db: Session = Depends(get_db),
):
    hit(f"register:{client_ip(request)}", get_settings().registrations_per_hour, 3600)
    if not app_settings(db)["registration_open"]:
        raise HTTPException(403, "New registrations are closed at the moment.")
    try:
        user = create_user(db, data.email, data.password, data.display_name, data.timezone)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.") from None
    audit(db, user.id, "account.created")
    db.commit()
    if get_settings().email_enabled or get_settings().environment == "development":
        _send_verification(db, user, tasks)
    session, refresh = open_session(db, user, _device(request, x_client))
    return _tokens(response, session, refresh, _is_native(x_client))


@router.post("/login", response_model=TokenOut, dependencies=[Depends(per_ip("login", 20, 300))])
def login(
    data: LoginIn,
    request: Request,
    response: Response,
    x_client: str = Header(default="web"),
    db: Session = Depends(get_db),
):
    email = data.email.lower()
    hit(f"login-account:{email}", 10, 900)
    user = db.query(User).filter_by(email=email).first()
    valid = verify_password(data.password, user.password_hash if user else DUMMY_HASH)
    if not user or not valid:
        if user:
            audit(db, user.id, "login.failed")
            db.commit()
        raise HTTPException(401, "The email or password is incorrect.")
    if not user.is_active:
        raise HTTPException(403, "This account has been disabled.")
    audit(db, user.id, "login.succeeded", _device(request, x_client))
    session, refresh = open_session(db, user, _device(request, x_client))
    return _tokens(response, session, refresh, _is_native(x_client))


@router.post(
    "/refresh", response_model=TokenOut, dependencies=[Depends(per_ip("refresh", 60, 300))]
)
def refresh(
    data: RefreshIn,
    response: Response,
    cookie: str | None = Depends(refresh_cookie),
    x_client: str = Header(default="web"),
    db: Session = Depends(get_db),
):
    native = _is_native(x_client)
    token = data.refresh_token if native else cookie
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    session, fresh = rotate_session(db, token)
    return _tokens(response, session, fresh, native)


@router.post("/logout", status_code=204)
def logout(response: Response, pair=Depends(current_session), db: Session = Depends(get_db)):
    db.delete(pair[1])
    db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


@router.post("/verify", status_code=204)
def verify(data: TokenIn, db: Session = Depends(get_db)):
    user = _use_token(db, data.token, "verify")
    user.email_verified = True
    db.commit()


@router.post("/verify/resend", status_code=204, dependencies=[Depends(per_ip("resend", 5, 3600))])
def resend(
    tasks: BackgroundTasks, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if not get_settings().email_enabled:
        raise HTTPException(503, "Email is not set up on this server.")
    if not user.email_verified:
        _send_verification(db, user, tasks)


@router.post("/forgot", status_code=204, dependencies=[Depends(per_ip("forgot", 5, 900))])
def forgot(data: EmailIn, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.email_enabled and s.environment != "development":
        raise HTTPException(
            503, "Password reset by email is not set up on this server. Contact the administrator."
        )
    user = db.query(User).filter_by(email=data.email.lower(), is_active=True).first()
    # The answer is the same whether or not the address is registered.
    if user:
        link = _email_link(db, user, "reset", 1)
        tasks.add_task(
            send_email,
            user.email,
            "Reset your password",
            f"Open this link to choose a new password for JARVIS AI:\n\n{link}\n\n"
            "It works for one hour. If you did not ask for this, ignore this message.",
        )


def _end_sessions(db: Session, user: User, keep: str | None = None) -> None:
    for row in db.query(AuthSession).filter_by(user_id=user.id).all():
        if row.id != keep:
            db.delete(row)


@router.post("/reset", status_code=204, dependencies=[Depends(per_ip("reset", 10, 900))])
def reset(data: ResetIn, db: Session = Depends(get_db)):
    user = _use_token(db, data.token, "reset")
    user.password_hash = hash_password(data.password)
    user.email_verified = True  # the link was delivered to this address
    _end_sessions(db, user)
    audit(db, user.id, "password.reset")
    db.commit()


@router.post("/password", status_code=204)
def change_password(
    data: ChangePasswordIn, pair=Depends(current_session), db: Session = Depends(get_db)
):
    user, session = pair
    hit(f"password:{user.id}", 10, 900)
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "The current password is incorrect.")
    user.password_hash = hash_password(data.new_password)
    _end_sessions(db, user, keep=session.id)
    audit(db, user.id, "password.changed")
    db.commit()


@router.get("/sessions", response_model=list[SessionOut])
def sessions(pair=Depends(current_session), db: Session = Depends(get_db)):
    user, current = pair
    rows = db.query(AuthSession).filter(
        AuthSession.user_id == user.id, AuthSession.expires_at > utcnow()
    )
    out = [SessionOut.model_validate(r) for r in rows.order_by(AuthSession.rotated_at.desc())]
    for item in out:
        item.current = item.id == current.id
    return out


@router.delete("/sessions/{session_id}", status_code=204)
def end_session(session_id: str, pair=Depends(current_session), db: Session = Depends(get_db)):
    row = db.query(AuthSession).filter_by(id=session_id, user_id=pair[0].id).first()
    if not row:
        raise HTTPException(404, "Not found.")
    db.delete(row)
    audit(db, pair[0].id, "session.ended")
    db.commit()
