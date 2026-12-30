import os
import pathlib
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-tests"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["PUBLIC_URL"] = "http://localhost:5173"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"
os.environ["WEB_DIST"] = _tmp
for _name in (
    "LLM_PROVIDER",
    "STT_PROVIDER",
    "TAVILY_API_KEY",
    "GOOGLE_CLIENT_ID",
    "EMAIL_PROVIDER",
):
    os.environ[_name] = ""
pathlib.Path(_tmp, "index.html").write_text("<title>JARVIS</title>")

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app import limits
from app.ai import engine
from app.config import get_settings
from app.db import Base, SessionLocal
from app.db import engine as db_engine
from app.main import app
from app.models import User

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def schema():
    """Tests run on the schema the migrations build, not on metadata.create_all."""
    config = Config(str(pathlib.Path(__file__).parents[1] / "alembic.ini"))
    Base.metadata.drop_all(db_engine)
    with db_engine.begin() as c:
        c.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def clean():
    with db_engine.begin() as c:
        for table in reversed(Base.metadata.sorted_tables):
            c.execute(table.delete())
    limits.reset()
    yield


@pytest.fixture(scope="session")
def http():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


class Account:
    def __init__(self, http, email):
        self.http, self.email = http, email
        r = http.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": PASSWORD,
                "display_name": email.split("@")[0],
                "timezone": "Asia/Kolkata",
            },
            headers={"X-Client": "mobile"},
        )
        assert r.status_code == 201, r.text
        self.token = r.json()["access_token"]
        self.refresh = r.json()["refresh_token"]
        self.id = self.get("/api/me").json()["id"]

    def call(self, method, path, **kw):
        kw.setdefault("headers", {})["Authorization"] = f"Bearer {self.token}"
        return self.http.request(method, path, **kw)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.call("POST", path, json=json, **kw)

    def patch(self, path, json):
        return self.call("PATCH", path, json=json)

    def delete(self, path):
        return self.call("DELETE", path)


@pytest.fixture
def alice(http):
    return Account(http, "alice@example.com")


@pytest.fixture
def bob(http):
    return Account(http, "bob@example.com")


@pytest.fixture
def admin(http, db):
    account = Account(http, "owner@example.com")
    db.get(User, account.id).role = "admin"
    db.commit()
    return account


@pytest.fixture
def model(monkeypatch):
    """A scripted stand-in for the language model. Each entry is the events of one round."""

    class Script:
        def __init__(self):
            self.rounds, self.seen = [], []

        async def stream(self, system, messages, tools):
            self.seen.append(
                {
                    "system": system,
                    "messages": [dict(m) for m in messages],
                    "tools": [t["name"] for t in tools],
                }
            )
            events = self.rounds.pop(0)
            for event in events:
                if isinstance(event, Exception):
                    raise event
                if callable(event):
                    await event()
                else:
                    yield event

    script = Script()
    monkeypatch.setattr(engine, "provider_for", lambda db, user_id, photos=False: script)
    monkeypatch.setattr(get_settings(), "llm_provider", "custom")
    return script
