import time
from datetime import timedelta

import pytest

from app import security
from app.config import Settings, get_settings
from app.db import utcnow
from app.models import AuditLog, AuthSession, User
from app.routers import auth
from tests.conftest import PASSWORD


def test_register_validates_input(http):
    body = {"email": "a@example.com", "password": "short", "display_name": "A"}
    r = http.post("/api/auth/register", json=body)
    assert r.status_code == 422
    assert "short" not in r.text.replace("shorter", "")  # the password is never echoed
    body["password"] = PASSWORD
    assert http.post("/api/auth/register", json=body | {"timezone": "Mars/Base"}).status_code == 422
    assert http.post("/api/auth/register", json=body | {"role": "admin"}).status_code == 422
    assert http.post("/api/auth/register", json=body).status_code == 201
    assert (
        http.post("/api/auth/register", json=body | {"email": "A@Example.com"}).status_code == 409
    )


def test_passwords_are_hashed(alice, db):
    stored = db.get(User, alice.id).password_hash
    assert stored.startswith("$argon2id$") and PASSWORD not in stored


def test_login_answers_alike_for_unknown_and_wrong(http, alice):
    a = http.post("/api/auth/login", json={"email": alice.email, "password": "wrong"})
    b = http.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert (a.status_code, a.json()) == (b.status_code, b.json())
    assert a.status_code == 401


def test_browser_gets_cookie_and_not_token(http, alice):
    r = http.post("/api/auth/login", json={"email": alice.email, "password": PASSWORD})
    cookie = r.headers["set-cookie"]
    assert r.json()["refresh_token"] is None
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/auth" in cookie
    assert http.post("/api/auth/refresh", json={}).status_code == 200
    http.cookies.clear()
    assert http.post("/api/auth/refresh", json={}).status_code == 401


def test_refresh_rotation_and_replay(http, alice, db):
    def refresh(token):
        return http.post(
            "/api/auth/refresh", json={"refresh_token": token}, headers={"X-Client": "mobile"}
        )

    first = refresh(alice.refresh)
    assert first.status_code == 200 and first.json()["refresh_token"] != alice.refresh
    # A retry straight away is a lost response, not an attack.
    second = refresh(alice.refresh)
    assert second.status_code == 200
    session = db.query(AuthSession).one()
    session.rotated_at = utcnow() - timedelta(minutes=5)
    old = session.previous_hash
    session.token_hash, session.previous_hash = old, security.hash_token(alice.refresh)
    db.commit()
    assert refresh(alice.refresh).status_code == 401
    db.expire_all()
    assert db.query(AuthSession).count() == 0
    assert alice.get("/api/me").status_code == 401


def test_logout_ends_access_at_once(alice):
    assert alice.post("/api/auth/logout").status_code == 204
    assert alice.get("/api/me").status_code == 401


def test_token_rules(http, alice, monkeypatch):
    assert http.get("/api/me").status_code == 401
    for token in ("junk", security.sign("google", {"sub": alice.id, "sid": "x"}, 5)):
        r = http.get("/api/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401
    expired = security.sign("access", {"sub": alice.id, "sid": "x"}, -1)
    assert http.get("/api/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_change_password_ends_other_sessions(http, alice):
    other = http.post(
        "/api/auth/login",
        json={"email": alice.email, "password": PASSWORD},
        headers={"X-Client": "desktop"},
    ).json()["access_token"]
    assert len(alice.get("/api/auth/sessions").json()) == 2
    bad = {"current_password": "nope", "new_password": "another long password"}
    assert alice.post("/api/auth/password", bad).status_code == 400
    good = bad | {"current_password": PASSWORD}
    assert alice.post("/api/auth/password", good).status_code == 204
    assert http.get("/api/me", headers={"Authorization": f"Bearer {other}"}).status_code == 401
    assert alice.get("/api/me").status_code == 200


def test_reset_by_email(http, alice, monkeypatch):
    sent = []
    s = get_settings()
    for key, value in {
        "email_provider": "resend",
        "resend_api_key": "k",
        "email_from": "a@b.c",
    }.items():
        monkeypatch.setattr(s, key, value)
    monkeypatch.setattr(auth, "send_email", lambda to, subject, text: sent.append((to, text)))
    assert http.post("/api/auth/forgot", json={"email": "nobody@example.com"}).status_code == 204
    assert sent == []
    assert http.post("/api/auth/forgot", json={"email": alice.email}).status_code == 204
    token = sent[0][1].split("#token=")[1].split()[0]
    body = {"token": token, "password": "a brand new password"}
    assert http.post("/api/auth/reset", json=body).status_code == 204
    assert http.post("/api/auth/reset", json=body).status_code == 400  # single use
    assert alice.get("/api/me").status_code == 401
    login = {"email": alice.email, "password": "a brand new password"}
    assert http.post("/api/auth/login", json=login).status_code == 200
    http.cookies.clear()


def test_reset_is_honest_when_email_is_off(http, alice):
    assert http.post("/api/auth/forgot", json={"email": alice.email}).status_code == 503


def test_login_rate_limit(http, alice):
    body = {"email": alice.email, "password": "wrong"}
    codes = [http.post("/api/auth/login", json=body).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_delete_account_removes_everything(alice, db):
    alice.post("/api/tasks", {"title": "x"})
    alice.post("/api/memories", {"content": "likes tea"})
    assert alice.post("/api/me/delete", {"password": "wrong"}).status_code == 400
    assert alice.post("/api/me/delete", {"password": PASSWORD}).status_code == 204
    from app.db import Base

    for table in Base.metadata.sorted_tables:
        if "user_id" in table.c and table.name != "audit_logs":
            assert db.execute(table.select()).first() is None, table.name
    assert db.query(User).count() == 0
    assert db.query(AuditLog).filter_by(action="account.deleted").one().user_id is None


def test_production_refuses_weak_settings():
    with pytest.raises(ValueError):
        Settings(
            environment="production",
            public_url="https://x.example",
            _env_file=None,
            secret_key="development-only-secret-change-me-0123456789",
        )
    with pytest.raises(ValueError):
        Settings(
            environment="production",
            secret_key="x" * 40,
            public_url="http://x.example",
            _env_file=None,
        )


def test_unknown_email_takes_as_long_as_a_known_one(http, alice):
    def timed(email):
        start = time.perf_counter()
        http.post("/api/auth/login", json={"email": email, "password": "wrong"})
        return time.perf_counter() - start

    timed(alice.email)
    known, unknown = timed(alice.email), timed("nobody@example.com")
    assert unknown > known * 0.4
