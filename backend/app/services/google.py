"""Google OAuth, Gmail and Calendar, using Google's REST endpoints directly."""

import base64
import json
from datetime import timedelta
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import utcnow
from ..models import Integration
from ..security import decrypt, encrypt

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
SCOPES = {
    "gmail": [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
    ],
    "google_calendar": ["https://www.googleapis.com/auth/calendar.events"],
}


class GoogleError(RuntimeError):
    pass


def redirect_uri() -> str:
    return get_settings().public_url.rstrip("/") + "/connect/google"


def authorize_url(service: str, state: str) -> str:
    return (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": get_settings().google_client_id,
                "redirect_uri": redirect_uri(),
                "response_type": "code",
                "scope": " ".join(["openid", "email", *SCOPES[service]]),
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
            }
        )
    )


def _token(**data) -> dict:
    s = get_settings()
    data |= {"client_id": s.google_client_id, "client_secret": s.google_client_secret}
    try:
        response = httpx.post(TOKEN_URL, data=data, timeout=15)
    except httpx.HTTPError as exc:
        raise GoogleError("Google could not be reached.") from exc
    if response.status_code != 200:
        raise GoogleError("Google refused the sign-in. Connect the account again.")
    return response.json()


def connect(db: Session, user_id: str, service: str, code: str) -> Integration:
    tokens = _token(grant_type="authorization_code", code=code, redirect_uri=redirect_uri())
    granted = set(tokens.get("scope", "").split())
    if not set(SCOPES[service]) <= granted:
        raise GoogleError("Not all requested permissions were granted, so nothing was connected.")
    if not tokens.get("refresh_token"):
        raise GoogleError("Google did not return a long-lived sign-in. Try connecting again.")
    account = ""
    if "." in tokens.get("id_token", ""):
        # Received directly from Google over TLS, so the payload can be read without a signature.
        payload = tokens["id_token"].split(".")[1]
        account = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get(
            "email", ""
        )
    row = db.query(Integration).filter_by(user_id=user_id, service=service).first()
    row = row or Integration(user_id=user_id, service=service)
    row.account = account
    row.secret = encrypt(_pack(tokens, tokens["refresh_token"]))
    db.add(row)
    db.commit()
    return row


def _pack(tokens: dict, refresh_token: str) -> str:
    expires = utcnow() + timedelta(seconds=int(tokens.get("expires_in", 3600)) - 60)
    return json.dumps(
        {
            "access_token": tokens["access_token"],
            "refresh_token": refresh_token,
            "expires": expires.timestamp(),
        }
    )


def disconnect(db: Session, row: Integration) -> None:
    """Revoke at Google where possible, and always remove our copy."""
    try:
        token = json.loads(decrypt(row.secret))["refresh_token"]
        httpx.post(REVOKE_URL, data={"token": token}, timeout=10)
    except Exception:
        pass
    db.delete(row)
    db.commit()


def call(db: Session, user_id: str, service: str, method: str, url: str, **kwargs) -> dict:
    row = db.query(Integration).filter_by(user_id=user_id, service=service).first()
    if not row:
        raise GoogleError("That Google account is not connected. Connect it in Settings.")
    secret = json.loads(decrypt(row.secret))
    if secret["expires"] < utcnow().timestamp():
        tokens = _token(grant_type="refresh_token", refresh_token=secret["refresh_token"])
        row.secret = encrypt(_pack(tokens, tokens.get("refresh_token", secret["refresh_token"])))
        db.commit()
        secret = json.loads(decrypt(row.secret))
    try:
        response = httpx.request(
            method,
            url,
            headers={"Authorization": f"Bearer {secret['access_token']}"},
            timeout=20,
            **kwargs,
        )
    except httpx.HTTPError as exc:
        raise GoogleError("Google could not be reached.") from exc
    if response.status_code >= 400:
        raise GoogleError(f"Google refused the request ({response.status_code}).")
    return response.json() if response.content else {}


def search_mail(db: Session, user_id: str, query: str, limit: int) -> list[dict]:
    found = call(
        db, user_id, "gmail", "GET", f"{GMAIL}/messages", params={"q": query, "maxResults": limit}
    )
    out = []
    for item in found.get("messages", []):
        message = call(
            db,
            user_id,
            "gmail",
            "GET",
            f"{GMAIL}/messages/{item['id']}",
            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
        )
        headers = {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}
        out.append(
            {
                "from": headers.get("from", ""),
                "subject": headers.get("subject", ""),
                "date": headers.get("date", ""),
                "snippet": message.get("snippet", ""),
            }
        )
    return out


def send_mail(db: Session, user_id: str, to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["To"], message["Subject"] = to, subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    call(db, user_id, "gmail", "POST", f"{GMAIL}/messages/send", json={"raw": raw})


def list_events(db: Session, user_id: str, start: str, end: str) -> list[dict]:
    params = {
        "timeMin": start,
        "timeMax": end,
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 30,
    }
    data = call(db, user_id, "google_calendar", "GET", CALENDAR, params=params)
    return [
        {
            "title": e.get("summary", "(no title)"),
            "start": e["start"].get("dateTime", e["start"].get("date")),
            "end": e["end"].get("dateTime", e["end"].get("date")),
            "location": e.get("location", ""),
        }
        for e in data.get("items", [])
    ]


def create_event(
    db: Session, user_id: str, title: str, start: str, end: str, tz: str, location: str
) -> str:
    body = {
        "summary": title,
        "location": location,
        "start": {"dateTime": start, "timeZone": tz},
        "end": {"dateTime": end, "timeZone": tz},
    }
    return call(db, user_id, "google_calendar", "POST", CALENDAR, json=body).get("htmlLink", "")
