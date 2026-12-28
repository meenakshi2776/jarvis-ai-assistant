import io
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from reportlab.pdfgen import canvas

from app.config import get_settings
from app.models import ErrorLog, Notification, NotificationPreferences, Reminder, Task, User
from app.services import documents, fetch, google, notify
from app.tools import catalog
from app.tools.registry import REGISTRY, Context, ToolError, parse

NOW = datetime(2030, 5, 1, 6, 0, tzinfo=UTC)  # 11:30 in India


def pdf(*pages):
    out = io.BytesIO()
    c = canvas.Canvas(out)
    for page in pages:
        for i, line in enumerate(page.split("\n")):
            c.drawString(50, 780 - i * 16, line)
        c.showPage()
    c.save()
    return out.getvalue()


# --- Reminders, tasks and briefings -------------------------------------------------------------


def test_due_reminder_is_delivered_once(alice, db):
    db.add(Reminder(user_id=alice.id, text="Stretch", remind_at=NOW - timedelta(minutes=1)))
    db.commit()
    assert notify.tick(db, NOW)["reminders"] == 1
    assert notify.tick(db, NOW)["reminders"] == 0
    assert alice.get("/api/notifications").json()[0]["title"] == "Stretch"
    assert alice.get("/api/reminders").json()[0]["status"] == "delivered"


def test_repeating_reminder_moves_on(alice, db):
    db.add(
        Reminder(
            user_id=alice.id,
            text="Pills",
            remind_at=NOW - timedelta(days=3, minutes=5),
            repeat="daily",
        )
    )
    db.commit()
    notify.tick(db, NOW)
    db.expire_all()
    row = db.query(Reminder).one()
    assert row.status == "scheduled" and row.remind_at == NOW + timedelta(days=1, minutes=-5)


def test_repeat_keeps_local_time_across_clock_change():
    tz = ZoneInfo("Europe/London")  # clocks go forward on 31 March 2030
    before = datetime(2030, 3, 30, 9, 0, tzinfo=tz).astimezone(UTC)
    after = notify.next_occurrence(before, "daily", tz, before + timedelta(minutes=1))
    assert after.astimezone(tz).hour == 9 and after - before == timedelta(hours=23)


def test_preferences_are_respected(alice, db):
    alice.patch("/api/me/notifications", {"reminders": False, "tasks": False})
    db.add(Reminder(user_id=alice.id, text="Quiet", remind_at=NOW))
    db.add(Task(user_id=alice.id, title="Quiet", due_at=NOW))
    db.commit()
    notify.tick(db, NOW)
    assert db.query(Notification).count() == 0


def test_briefing_once_a_day_at_the_chosen_time(alice, db):
    alice.patch("/api/me/notifications", {"briefing": True, "briefing_time": "11:30"})
    db.add(
        Task(
            user_id=alice.id, title="File taxes", due_at=NOW + timedelta(hours=3), due_notified=True
        )
    )
    db.commit()
    assert notify.tick(db, NOW - timedelta(minutes=5))["briefings"] == 0
    assert notify.tick(db, NOW)["briefings"] == 1
    assert notify.tick(db, NOW + timedelta(minutes=1))["briefings"] == 0
    assert "File taxes (2:30 PM)" in db.query(Notification).one().body
    assert db.query(NotificationPreferences).one().last_briefing_on == "2030-05-01"


def test_validation(alice):
    past = "2001-01-01T00:00:00Z"
    assert alice.post("/api/reminders", {"text": "x", "remind_at": past}).status_code == 422
    naive = {"text": "x", "remind_at": "2030-01-01T00:00:00"}
    assert alice.post("/api/reminders", naive).status_code == 422
    task = alice.post("/api/tasks", {"title": "  Tidy  "}).json()
    assert task["title"] == "Tidy"
    path = f"/api/tasks/{task['id']}"
    assert alice.patch(path, {"status": "nonsense"}).status_code == 422
    assert alice.patch(path, {"title": None}).status_code == 422
    done = alice.patch(path, {"status": "done"}).json()
    assert (
        done["completed_at"]
        and alice.patch(path, {"status": "todo"}).json()["completed_at"] is None
    )
    assert alice.patch("/api/me/assistant", {"wake_phrase": "hey friday"}).status_code == 422


# --- Documents ----------------------------------------------------------------------------------


def upload(who, name, data):
    return who.post("/api/documents", files={"file": (name, data)})


def test_pdf_is_read_and_searched_by_page(alice, db):
    data = pdf("Lease agreement\nThe tenant is Ravi.", "The deposit is 40000 rupees.")
    r = upload(alice, "lease.pdf", data)
    assert r.status_code == 201 and r.json()["pages"] == 2
    hits = documents.search(db, alice.id, "how much is the deposit?")
    assert hits[0][0].page == 2 and "40000" in hits[0][0].content
    assert alice.get(f"/api/documents/{r.json()['id']}/file").content == data
    ctx = Context(db, db.get(User, alice.id))
    whole = REGISTRY["read_document"].handler(ctx, catalog.ReadDocument(document_id=r.json()["id"]))
    assert "Ravi" in whole["text"] and whole["parts"] == 1


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("a.exe", b"MZ\x00", "Upload a PDF"),
        ("a.txt", b"%PDF-1.4 not text", "is a PDF"),
        ("a.pdf", b"%PDF-1.4 rubbish", "damaged"),
        ("a.txt", b"\xff\xfe\x00", "UTF-8"),
        ("a.txt", b"  ", "empty"),
    ],
)
def test_bad_files_are_refused(alice, name, data, reason):
    r = upload(alice, name, data)
    assert r.status_code == 422 and reason in r.json()["detail"]


def test_upload_limits_and_names(alice, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    assert upload(alice, "big.txt", b"a" * (1024 * 1024 + 1)).status_code == 413
    r = upload(alice, "../../etc/passwd.txt", b"hello")
    assert r.json()["filename"] == "passwd.txt"
    monkeypatch.setattr(get_settings(), "max_storage_mb", 0)
    assert upload(alice, "b.txt", b"hello").status_code == 413


def test_chunks_cover_the_text():
    text = " ".join(f"word{i}" for i in range(3000))
    pieces = documents.chunk([text])
    assert all(len(p) <= documents.CHUNK_CHARS for _, p in pieces)
    assert {w for _, p in pieces for w in p.split()} >= set(text.split())


# --- Web pages and information ------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "file:///etc/passwd",
        "http://user:pw@example.com/",
        "http://8.8.8.8:5432/",
        "http://0/",
        "http://2130706433/",
    ],
)
def test_private_addresses_are_refused(url):
    with pytest.raises(fetch.FetchError):
        fetch.fetch(url)


def test_redirect_to_private_address_is_refused(monkeypatch):
    real = fetch.public_address
    monkeypatch.setattr(
        fetch, "public_address", lambda h, p: "93.184.216.34" if h == "ok.example" else real(h, p)
    )

    def answer(request):
        assert request.url.host == "93.184.216.34" and request.headers["host"] == "ok.example"
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

    with pytest.raises(fetch.FetchError, match="public internet"):
        fetch.fetch("https://ok.example/", httpx.Client(transport=httpx.MockTransport(answer)))


def test_page_text(monkeypatch):
    html = b"<title>T</title><nav>menu</nav><article><p>Body text</p><script>x()</script></article>"
    monkeypatch.setattr(fetch, "fetch", lambda u: (u, "text/html", html))
    page = fetch.readable("https://ok.example")
    assert page["title"] == "T" and page["text"] == "Body text"


@pytest.fixture
def ctx(alice, db):
    return Context(db, db.get(User, alice.id))


def use(ctx, name, **args):
    item = REGISTRY[name]
    return item.handler(ctx, parse(item, args))


def test_weather_and_currency(ctx, monkeypatch):
    def answer(url, **_):
        if "geocoding" in url:
            place = {"name": "Hyderabad", "country": "India", "latitude": 17.4, "longitude": 78.5}
            return {"results": [place]}
        if "open-meteo" in url:
            return {
                "current": {
                    "weather_code": 61,
                    "temperature_2m": 27,
                    "apparent_temperature": 30,
                    "relative_humidity_2m": 80,
                    "wind_speed_10m": 9,
                },
                "daily": {
                    "time": ["2030-05-01"],
                    "weather_code": [95],
                    "temperature_2m_max": [31],
                    "temperature_2m_min": [24],
                    "precipitation_probability_max": [90],
                },
            }
        return {"rates": {"INR": 80.0}, "date": "2030-05-01"}

    monkeypatch.setattr(catalog, "_get_json", answer)
    weather = use(ctx, "get_weather", place="Hyderabad")
    assert weather["now"]["conditions"] == "light rain"
    assert weather["forecast"][0]["conditions"] == "thunderstorm"
    money = use(ctx, "convert_currency", amount=2.5, from_currency="usd", to_currency="inr")
    assert money["amount"] == 200.0


def test_news(ctx, monkeypatch):
    rss = (
        b"<rss><channel><item><title>Headline</title><link>https://bbc.co.uk/1</link>"
        b"<pubDate>Wed, 01 May 2030 05:00:00 GMT</pubDate></item></channel></rss>"
    )
    request = httpx.Request("GET", "https://x")
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: httpx.Response(200, content=rss, request=request)
    )
    assert use(ctx, "get_news")["stories"][0]["headline"] == "Headline"


def test_unreachable_service_is_a_clear_failure(ctx, monkeypatch):
    def down(*a, **k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "get", down)
    with pytest.raises(ToolError, match="could not be reached"):
        use(ctx, "get_weather", place="Pune")


# --- Google -------------------------------------------------------------------------------------


def test_google_connect_is_bound_to_the_account(alice, bob, db, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "id")
    monkeypatch.setattr(s, "google_client_secret", "secret")
    url = alice.post("/api/integrations/google/gmail/start").json()["url"]
    state = httpx.URL(url).params["state"]
    monkeypatch.setattr(
        google,
        "_token",
        lambda **k: {
            "access_token": "at",
            "refresh_token": "rt-private",
            "expires_in": 3600,
            "scope": " ".join(google.SCOPES["gmail"]),
        },
    )
    body = {"state": state, "code": "c"}
    # Bob being tricked into opening Alice's link must not attach his mailbox to her account.
    assert bob.post("/api/integrations/google/complete", body).status_code == 400
    assert alice.post("/api/integrations/google/complete", body).status_code == 200
    from app.models import Integration

    assert "rt-private" not in db.query(Integration).one().secret
    calls = []
    monkeypatch.setattr(httpx, "post", lambda url, **k: calls.append((url, k["data"])))
    assert alice.delete("/api/integrations/gmail").status_code == 204
    assert calls == [(google.REVOKE_URL, {"token": "rt-private"})]


def test_google_partial_consent_is_refused(alice, db, monkeypatch):
    monkeypatch.setattr(google, "_token", lambda **k: {"access_token": "a", "scope": "openid"})
    with pytest.raises(google.GoogleError, match="permissions"):
        google.connect(db, alice.id, "gmail", "c")


# --- Voice, push, admin and service -------------------------------------------------------------


def test_transcription(alice, monkeypatch):
    clip = {"file": ("a.webm", b"x" * 500)}
    assert alice.post("/api/voice/transcribe", files=clip).status_code == 503
    s = get_settings()
    monkeypatch.setattr(s, "stt_provider", "groq")
    monkeypatch.setattr(s, "stt_model", "whisper")

    async def answer(self, url, **k):
        assert k["data"] == {"model": "whisper", "language": "hi"}
        return httpx.Response(200, json={"text": " namaste "}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", answer)
    r = alice.post("/api/voice/transcribe", files=clip, data={"language": "hi-IN"})
    assert r.json() == {"text": "namaste"}
    assert (
        alice.post("/api/voice/transcribe", files={"file": ("a.exe", b"x" * 500)}).status_code
        == 422
    )


def test_push_targets_are_restricted(alice):
    keys = {"p256dh": "a", "auth": "b"}
    for endpoint, code in [
        ("https://fcm.googleapis.com/fcm/send/x", 204),
        ("https://updates.push.services.mozilla.com/x", 204),
        ("http://127.0.0.1/x", 422),
        ("https://evilgoogleapis.com/x", 422),
        ("https://internal.example/x", 422),
    ]:
        body = {"kind": "web", "endpoint": endpoint, "keys": keys}
        assert alice.post("/api/push", body).status_code == code, endpoint
    assert (
        alice.post("/api/push", {"kind": "expo", "endpoint": "ExponentPushToken[x]"}).status_code
        == 204
    )


def test_admin_area_is_closed_to_users(http, alice):
    for path in ("stats", "health", "users", "settings", "errors", "audit"):
        assert alice.get(f"/api/admin/{path}").status_code == 403
        assert http.get(f"/api/admin/{path}").status_code == 401
    assert alice.patch(f"/api/admin/users/{alice.id}", {"role": "admin"}).status_code == 403


def test_admin_sees_counts_but_no_content(admin, alice):
    alice.post("/api/memories", {"content": "private-fact"})
    alice.post("/api/tasks", {"title": "private-task"})
    pages = [
        admin.get(f"/api/admin/{p}")
        for p in ("stats", "health", "users", "settings", "errors", "audit")
    ]
    assert all(p.status_code == 200 for p in pages)
    text = "".join(p.text for p in pages)
    assert "private-" not in text and "password_hash" not in text and "argon2" not in text


def test_disabling_an_account(http, admin, alice):
    assert admin.patch(f"/api/admin/users/{alice.id}", {"is_active": False}).status_code == 200
    assert alice.get("/api/me").status_code == 401
    r = http.post(
        "/api/auth/login", json={"email": alice.email, "password": "correct horse battery"}
    )
    assert r.status_code == 403
    assert admin.patch(f"/api/admin/users/{admin.id}", {"is_active": False}).status_code == 400


def test_global_settings(http, admin, alice):
    body = {"registration_open": False, "announcement": "Maintenance tonight"}
    assert admin.patch("/api/admin/settings", body).status_code == 200
    assert http.get("/api/public").json()["announcement"] == "Maintenance tonight"
    new = {"email": "z@example.com", "password": "long enough pw", "display_name": "Z"}
    assert http.post("/api/auth/register", json=new).status_code == 403
    assert alice.get("/api/notifications").json()[0]["body"] == "Maintenance tonight"


def test_errors_are_logged_without_content(alice, monkeypatch, db):
    def boom(*a):
        raise RuntimeError("contains private data")

    monkeypatch.setattr("app.routers.me.today", boom)
    r = alice.get("/api/me/today")
    assert r.status_code == 500 and "private" not in r.text and r.json()["request_id"]
    row = db.query(ErrorLog).one()
    assert row.kind == "RuntimeError" and row.source == "GET /api/me/today"


def test_service_pages(http, monkeypatch):
    r = http.get("/api/health")
    assert (
        r.json() == {"status": "ok"}
        and "default-src 'self'" in r.headers["content-security-policy"]
    )
    assert "JARVIS" in http.get("/chat/123").text
    assert http.get("/%2e%2e/%2e%2e/etc/passwd").text == http.get("/").text
    assert http.get("/api/nothing").status_code == 404
    assert http.post("/api/internal/tick").status_code == 404
    monkeypatch.setattr(get_settings(), "tick_secret", "s3cret")
    assert http.post("/api/internal/tick", headers={"X-Tick-Secret": "wrong"}).status_code == 404
    assert http.post("/api/internal/tick", headers={"X-Tick-Secret": "s3cret"}).status_code == 200


def test_first_admin_is_created_and_takes_back_the_address(http, db, monkeypatch):
    from app.main import ensure_admin
    from tests.conftest import Account

    squatter = Account(http, "boss@example.com")
    s = get_settings()
    monkeypatch.setattr(s, "admin_email", "Boss@example.com")
    monkeypatch.setattr(s, "admin_password", "the real owner's password")
    ensure_admin()
    assert squatter.get("/api/admin/stats").status_code in (401, 403)
    body = {"email": "boss@example.com", "password": "the real owner's password"}
    token = http.post("/api/auth/login", json=body).json()["access_token"]
    http.cookies.clear()
    r = http.get("/api/admin/stats", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_database_enforces_values(alice, db):
    from sqlalchemy.exc import IntegrityError

    db.add(Task(user_id=alice.id, title="x", status="bogus"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(Task(user_id="no-such-user", title="x"))
    with pytest.raises(IntegrityError):
        db.commit()
