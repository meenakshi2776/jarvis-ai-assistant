"""One account must never reach another's data, by any route."""

from datetime import timedelta

import pytest

from app.ai.providers import TextDelta, ToolCall
from app.db import utcnow
from app.models import Integration, Memory, ToolExecution
from app.security import encrypt


@pytest.fixture
def filled(alice, model, db):
    """Alice's account with one of everything. Returns the ids."""
    later = (utcnow() + timedelta(days=1)).isoformat()
    model.rounds = [[TextDelta("Alice-secret answer")]]
    chat = alice.post("/api/chat", {"text": "Alice-secret question"}).json()
    ids = {
        "conversations": chat["conversation_id"],
        "tasks": alice.post("/api/tasks", {"title": "Alice-secret task"}).json()["id"],
        "reminders": alice.post(
            "/api/reminders", {"text": "Alice-secret reminder", "remind_at": later}
        ).json()["id"],
        "memories": alice.post("/api/memories", {"content": "Alice-secret memory"}).json()["id"],
        "documents": alice.post(
            "/api/documents", files={"file": ("secret.txt", b"Alice-secret document text")}
        ).json()["id"],
    }
    record = ToolExecution(
        user_id=alice.id,
        tool="delete_task",
        label="Alice-secret action",
        arguments={"id": ids["tasks"], "title": ""},
        status="needs_confirmation",
    )
    db.add(record)
    db.add(
        Integration(
            user_id=alice.id,
            service="gmail",
            account="alice-secret@gmail.com",
            secret=encrypt("{}"),
        )
    )
    db.commit()
    ids["activity"] = record.id
    return ids


LISTS = [
    "/api/conversations",
    "/api/conversations?q=secret",
    "/api/tasks",
    "/api/reminders",
    "/api/memories",
    "/api/documents",
    "/api/activity",
    "/api/notifications",
    "/api/integrations",
    "/api/me",
    "/api/me/today",
    "/api/me/export",
    "/api/auth/sessions",
]


@pytest.mark.parametrize("path", LISTS)
def test_lists_show_only_own_records(filled, bob, path):
    r = bob.get(path)
    assert r.status_code == 200
    assert "secret" not in r.text.lower()


def test_ids_of_others_look_missing(filled, alice, bob):
    attempts = [
        ("GET", f"/api/conversations/{filled['conversations']}", None),
        ("PATCH", f"/api/conversations/{filled['conversations']}", {"title": "mine"}),
        ("DELETE", f"/api/conversations/{filled['conversations']}", None),
        ("PATCH", f"/api/tasks/{filled['tasks']}", {"title": "mine"}),
        ("DELETE", f"/api/tasks/{filled['tasks']}", None),
        ("PATCH", f"/api/reminders/{filled['reminders']}", {"text": "mine"}),
        ("DELETE", f"/api/reminders/{filled['reminders']}", None),
        ("PATCH", f"/api/memories/{filled['memories']}", {"content": "mine"}),
        ("DELETE", f"/api/memories/{filled['memories']}", None),
        ("GET", f"/api/documents/{filled['documents']}/file", None),
        ("DELETE", f"/api/documents/{filled['documents']}", None),
        ("POST", f"/api/activity/{filled['activity']}/decision", {"approve": True}),
        ("DELETE", "/api/integrations/gmail", None),
        ("DELETE", f"/api/auth/sessions/{alice.get('/api/auth/sessions').json()[0]['id']}", None),
    ]
    for method, path, body in attempts:
        r = bob.call(method, path, json=body)
        assert r.status_code == 404, (method, path, r.text)
    assert alice.get(f"/api/conversations/{filled['conversations']}").json()["messages"]
    assert alice.get("/api/tasks").json()[0]["title"] == "Alice-secret task"
    bob.delete("/api/memories")
    assert len(alice.get("/api/memories").json()) == 1


def test_model_context_and_tools_stay_inside_the_account(filled, bob, model):
    model.seen.clear()
    model.rounds = [
        [
            ToolCall("1", "list_tasks", "{}"),
            ToolCall("2", "update_task", f'{{"id": "{filled["tasks"]}", "status": "done"}}'),
            ToolCall("3", "list_reminders", "{}"),
        ],
        [TextDelta("done")],
    ]
    r = bob.post("/api/chat", {"text": "show everything"})
    assert r.status_code == 200
    assert "secret" not in str(model.seen).lower()
    # Bob has no documents, so tools for reading them are not even offered.
    assert "search_documents" not in model.seen[0]["tools"]
    statuses = {t["tool"]: t["status"] for t in r.json()["message"]["tools"]}
    assert statuses == {
        "list_tasks": "succeeded",
        "update_task": "failed",
        "list_reminders": "succeeded",
    }


def test_cannot_continue_someone_elses_conversation(filled, bob, model):
    model.rounds = [[TextDelta("x")]]
    r = bob.post("/api/chat", {"text": "hi", "conversation_id": filled["conversations"]})
    assert r.status_code == 502 and "no longer exists" in r.text


def test_forged_owner_is_refused(alice, bob, db):
    assert bob.post("/api/tasks", {"title": "x", "user_id": alice.id}).status_code == 422
    assert db.query(Memory).filter_by(user_id=alice.id).count() == 0


def test_every_user_table_is_scoped():
    """A new table with a user_id must cascade when the account is deleted."""
    from app.db import Base

    for table in Base.metadata.sorted_tables:
        if "user_id" in table.c and table.name != "audit_logs":
            key = next(iter(table.c.user_id.foreign_keys))
            assert key.ondelete == "CASCADE" and not table.c.user_id.nullable, table.name
