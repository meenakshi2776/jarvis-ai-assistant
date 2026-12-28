"""Connected accounts and speech recognition."""

import json
import secrets
import tempfile
from functools import lru_cache

import httpx
import jwt
from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from ..ai.providers import OPENAI_COMPATIBLE, ProviderError, build
from ..config import get_settings
from ..db import get_db
from ..limits import hit
from ..models import Integration, User
from ..schemas import IntegrationOut, LlmKeyIn, OAuthCompleteIn
from ..security import audit, current_user, encrypt, sign, unsign
from ..services import google

router = APIRouter(prefix="/api")
GOOGLE_SERVICES = ("gmail", "google_calendar")


@router.get("/integrations", response_model=list[IntegrationOut], tags=["Integrations"])
def integrations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = {r.service: r for r in db.query(Integration).filter_by(user_id=user.id)}
    out = [
        IntegrationOut(
            service=name,
            available=get_settings().google_enabled,
            connected=name in rows,
            account=rows[name].account if name in rows else "",
        )
        for name in GOOGLE_SERVICES
    ]
    llm = rows.get("llm")
    out.append(
        IntegrationOut(
            service="llm",
            available=True,
            connected=bool(llm),
            account=llm.account if llm else "",
            provider=llm.config["provider"] if llm else "",
            model=llm.config["model"] if llm else "",
        )
    )
    return out


@router.put("/integrations/llm", status_code=204, tags=["Integrations"])
async def set_llm_key(
    data: LlmKeyIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """Store the user's own AI key after checking that it works."""
    hit(f"llm-key:{user.id}", 10, 600)
    try:
        provider = build(data.provider, data.api_key, data.model, timeout=30)
        async for _ in provider.stream(
            "Reply with OK.", [{"role": "user", "content": "Reply with OK."}], []
        ):
            break
    except ProviderError as exc:
        raise HTTPException(422, str(exc)) from None
    row = db.query(Integration).filter_by(user_id=user.id, service="llm").first()
    row = row or Integration(user_id=user.id, service="llm")
    row.account = "…" + data.api_key[-4:]
    row.config = {"provider": data.provider, "model": data.model}
    row.secret = encrypt(json.dumps({"api_key": data.api_key}))
    db.add(row)
    audit(db, user.id, "integration.connected", "llm")
    db.commit()


@router.post("/integrations/google/{service}/start", tags=["Integrations"])
def google_start(service: str, user: User = Depends(current_user)):
    if service not in GOOGLE_SERVICES:
        raise HTTPException(404, "Not found.")
    if not get_settings().google_enabled:
        raise HTTPException(503, "Google sign-in is not set up on this server.")
    claims = {"sub": user.id, "svc": service, "nonce": secrets.token_hex(8)}
    return {"url": google.authorize_url(service, sign("google", claims, 10))}


@router.post("/integrations/google/complete", tags=["Integrations"])
def google_complete(
    data: OAuthCompleteIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """Finish connecting. Called by the signed-in web app, never directly by Google, so that a
    link started by one account cannot attach someone else's Google account to it."""
    try:
        claims = unsign("google", data.state)
    except jwt.PyJWTError:
        raise HTTPException(400, "This connection attempt expired. Start again.") from None
    if claims["sub"] != user.id:
        raise HTTPException(400, "This connection was started from a different account.")
    try:
        row = google.connect(db, user.id, claims["svc"], data.code)
    except google.GoogleError as exc:
        raise HTTPException(400, str(exc)) from None
    audit(db, user.id, "integration.connected", row.service)
    db.commit()
    return {"service": row.service, "account": row.account}


@router.delete("/integrations/{service}", status_code=204, tags=["Integrations"])
def disconnect(service: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.query(Integration).filter_by(user_id=user.id, service=service).first()
    if not row:
        raise HTTPException(404, "Not found.")
    if service == "llm":
        db.delete(row)
    else:
        google.disconnect(db, row)
    audit(db, user.id, "integration.disconnected", service)
    db.commit()


# --- Speech recognition --------------------------------------------------------------------------

AUDIO = {"webm": "audio/webm", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp4": "audio/mp4",
         "wav": "audio/wav", "mp3": "audio/mpeg"}  # fmt: skip
MAX_AUDIO = 8 * 1024 * 1024


@lru_cache
def _whisper(model: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise HTTPException(503, "Local speech recognition is not installed.") from None
    return WhisperModel(model or "base", device="cpu", compute_type="int8")


def _local(data: bytes, language: str) -> str:
    with tempfile.NamedTemporaryFile(suffix=".audio") as f:
        f.write(data)
        f.flush()
        segments, _ = _whisper(get_settings().stt_model).transcribe(
            f.name, language=language, vad_filter=True
        )
        return " ".join(s.text.strip() for s in segments)


@router.get("/voice/status", tags=["Voice"])
def voice_status(user: User = Depends(current_user)):
    return {"transcription": bool(get_settings().stt_provider)}


@router.post("/voice/transcribe", tags=["Voice"])
async def transcribe(
    file: UploadFile, language: str = Form(default="en"), user: User = Depends(current_user)
):
    """Turn one recording into text. The audio is not stored."""
    s = get_settings()
    if not s.stt_provider:
        raise HTTPException(503, "Speech recognition is not set up on this server.")
    hit(f"voice:{user.id}", 20, 60)
    data = await file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "That recording is too long.")
    if len(data) < 200:
        raise HTTPException(422, "No sound was recorded.")
    suffix = (file.filename or "").rsplit(".", 1)[-1].lower()
    if suffix not in AUDIO:
        raise HTTPException(422, "That audio format is not supported.")
    language = language.split("-")[0].lower()[:3]
    if s.stt_provider == "local":
        return {"text": (await run_in_threadpool(_local, data, language)).strip()}
    if s.stt_provider not in OPENAI_COMPATIBLE:
        raise HTTPException(503, "Speech recognition is not set up correctly on this server.")
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                OPENAI_COMPATIBLE[s.stt_provider] + "/audio/transcriptions",
                headers={"Authorization": f"Bearer {s.stt_api_key}"},
                files={"file": (f"audio.{suffix}", data, AUDIO[suffix])},
                data={"model": s.stt_model, "language": language},
            )
            response.raise_for_status()
            return {"text": response.json()["text"].strip()}
    except (httpx.HTTPError, KeyError, ValueError):
        raise HTTPException(502, "Speech recognition failed. Try again.") from None
