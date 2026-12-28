import asyncio
import contextlib
import logging
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

from .config import get_settings
from .db import SessionLocal
from .limits import app_settings
from .models import AuthSession, ErrorLog, User
from .routers import admin, auth, chat, data, me, services
from .security import hash_password
from .services.hub import hub
from .services.notify import scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its request lines include query strings
log = logging.getLogger("jarvis")

CSP = (
    "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self' {socket}; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)


def ensure_admin() -> None:
    """Create the owner's account from ADMIN_EMAIL and ADMIN_PASSWORD on first start."""
    s = get_settings()
    if not (s.admin_email and s.admin_password):
        return
    if len(s.admin_password) < 10:
        log.error("ADMIN_PASSWORD needs at least 10 characters. No administrator was created.")
        return
    with SessionLocal() as db:
        if db.query(User).filter_by(role="admin").first():
            return
        user = db.query(User).filter_by(email=s.admin_email.lower()).first()
        if user:
            # Someone else may have registered the owner's address, so they are locked out first.
            for session in db.query(AuthSession).filter_by(user_id=user.id).all():
                db.delete(session)
            user.role, user.password_hash = "admin", hash_password(s.admin_password)
        else:
            user = auth.create_user(
                db, s.admin_email, s.admin_password, "Administrator", role="admin"
            )
        user.email_verified = True
        db.commit()
        log.info("Administrator account is ready")


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub.loop = asyncio.get_running_loop()
    background = None
    if get_settings().environment != "test":
        await asyncio.to_thread(ensure_admin)
        background = asyncio.create_task(scheduler())
    yield
    if background:
        background.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await background


app = FastAPI(
    title="JARVIS AI API",
    version="1.0.0",
    description="Backend for the JARVIS AI web, mobile and Windows apps.",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Client"],
)


def _record_error(request_id: str, source: str, exc: Exception) -> None:
    """Type and code location only. Exception messages can contain personal data."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "/app/" in f.filename]
    where = f"{Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
    with contextlib.suppress(Exception), SessionLocal() as db:
        db.add(
            ErrorLog(
                request_id=request_id, source=source[:200], kind=type(exc).__name__, location=where
            )
        )
        db.commit()


@app.middleware("http")
async def guard(request: Request, call_next):
    request_id = str(uuid.uuid4())
    if int(request.headers.get("content-length") or 0) > 25 * 1024 * 1024:
        return JSONResponse({"detail": "That request is too large."}, 413)
    try:
        response = await call_next(request)
    except Exception as exc:
        route = getattr(request.scope.get("route"), "path", "unknown route")
        log.exception("Request %s failed", request_id)
        await asyncio.to_thread(_record_error, request_id, f"{request.method} {route}", exc)
        response = JSONResponse(
            {"detail": "Something went wrong on our side.", "request_id": request_id}, 500
        )
    headers = response.headers
    headers["X-Request-ID"] = request_id
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "no-referrer"
    headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    if request.url.path != "/api/docs":  # its page loads scripts from a CDN
        socket = get_settings().public_url.rstrip("/").replace("http", "ws", 1)
        headers["Content-Security-Policy"] = CSP.replace("{socket}", socket)
    if request.url.path.startswith("/api"):
        headers.setdefault("Cache-Control", "no-store")
    if get_settings().is_production:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, exc: RequestValidationError):
    # The default answer repeats the input, which could be a password.
    errors = [
        {"field": ".".join(map(str, e["loc"][1:])), "message": e["msg"]} for e in exc.errors()
    ]
    first = errors[0] if errors else {"field": "", "message": "Invalid input"}
    message = first["message"].removeprefix("Value error, ")
    detail = f"{first['field'].replace('_', ' ').capitalize()}: {message}".removeprefix(": ")
    return JSONResponse(jsonable_encoder({"detail": detail, "errors": errors}), 422)


@app.get("/api/health", tags=["Status"])
def health():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "The database is unavailable.") from None
    return {"status": "ok"}


@app.get("/api/public", tags=["Status"])
def public():
    with SessionLocal() as db:
        s = app_settings(db)
    return {
        "registration_open": s["registration_open"],
        "announcement": s["announcement"],
        "password_reset": get_settings().email_enabled,
    }


for router in (auth, me, chat, data, services, admin):
    app.include_router(router.router)
app.include_router(admin.internal)

DIST = Path(get_settings().web_dist).resolve()


@app.get("/{path:path}", include_in_schema=False)
def web(path: str):
    """Serve the web app from the same origin, so its session cookie can stay first-party."""
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "Not found.")
    file = (DIST / path).resolve()
    if path and file.is_relative_to(DIST) and file.is_file():
        forever = path.startswith("assets/")
        cache = "public, max-age=31536000, immutable" if forever else "no-cache"
        return FileResponse(file, headers={"Cache-Control": cache})
    index = DIST / "index.html"
    if not index.is_file():
        raise HTTPException(404, "The web app has not been built.")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
