import asyncio
import json
import threading
from datetime import timedelta

import httpx
import pytest

from app.ai import engine
from app.ai.providers import (
    Anthropic,
    OpenAICompatible,
    ProviderError,
    TextDelta,
    ToolCall,
    Usage,
)
from app.db import utcnow
from app.models import Conversation, Message, Reminder, Task, ToolExecution, UsageDay


def test_chat_is_saved_and_continued(alice, model):
    model.rounds = [[TextDelta("Hel"), TextDelta("lo."), Usage(12, 3)], [TextDelta("Again.")]]
    first = alice.post("/api/chat", {"text": "Good morning"}).json()
    assert first["message"]["content"] == "Hello."
    alice.post("/api/chat", {"text": "And?", "conversation_id": first["conversation_id"]})
    assert [m["content"] for m in model.seen[1]["messages"]] == ["Good morning", "Hello.", "And?"]
    detail = alice.get(f"/api/conversations/{first['conversation_id']}").json()
    assert detail["title"] == "Good morning" and len(detail["messages"]) == 4


def test_settings_and_memory_shape_the_prompt(alice, model):
    alice.patch("/api/me/assistant", {"name": "Friday", "tone": "formal", "personality": "dry wit"})
    alice.post("/api/memories", {"content": "Is vegetarian"})
    model.rounds = [[TextDelta("a")], [TextDelta("b")]]
    alice.post("/api/chat", {"text": "hi"})
    prompt = model.seen[0]["system"]
    for part in ("You are Friday", "formal", "dry wit", "Is vegetarian", "Asia/Kolkata"):
        assert part in prompt
    alice.patch("/api/me/assistant", {"memory_enabled": False})
    alice.post("/api/chat", {"text": "hi"})
    assert "vegetarian" not in model.seen[1]["system"]
    assert "remember" not in model.seen[1]["tools"]


def test_reminder_through_the_model(alice, model, db):
    local = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT09:00")
    args = json.dumps({"text": "Call mum", "remind_at": local})
    model.rounds = [[ToolCall("c1", "create_reminder", args)], [TextDelta("Set.")]]
    r = alice.post("/api/chat", {"text": "Remind me to call mum"}).json()
    assert r["message"]["tools"][0]["status"] == "succeeded"
    # 09:00 in India is 03:30 UTC.
    assert db.query(Reminder).one().remind_at.strftime("%H:%M") == "03:30"
    result = json.loads(model.seen[1]["messages"][-1]["content"])
    assert result["status"] == "succeeded" and "Call mum" in result["result"]


@pytest.mark.parametrize(
    ("name", "arguments", "reason"),
    [
        ("create_reminder", '{"text": "x", "remind_at": "2001-01-01T09:00"}', "in the past"),
        ("create_reminder", '{"text": "x"}', "Invalid arguments"),
        ("create_reminder", "{broken", "not valid JSON"),
        ("create_task", '{"title": "x", "user_id": "someone"}', "Invalid arguments"),
        ("run_shell", '{"command": "rm -rf /"}', "not available"),
        ("desktop_open_app", '{"name": "calc"}', "not available"),
        ("send_email", '{"to": "a@b.co", "subject": "x", "body": "y"}', "not available"),
    ],
)
def test_bad_tool_requests_fail_and_the_model_is_told(alice, model, name, arguments, reason):
    model.rounds = [[ToolCall("1", name, arguments)], [TextDelta("Sorry.")]]
    tool = alice.post("/api/chat", {"text": "go"}).json()["message"]["tools"][0]
    assert tool["status"] == "failed" and reason in tool["result"]
    assert reason in model.seen[1]["messages"][-1]["content"]


def test_deleting_waits_for_approval(alice, model, db):
    task_id = alice.post("/api/tasks", {"title": "Old task"}).json()["id"]

    def ask():
        call = ToolCall("1", "delete_task", json.dumps({"id": task_id, "title": "Something else"}))
        model.rounds = [[call], [TextDelta("Please approve it.")]]
        return alice.post("/api/chat", {"text": "delete it"}).json()["message"]["tools"][0]

    tool = ask()
    assert tool["label"] == "Delete task: Old task"  # the real name, not the model's
    assert tool["status"] == "needs_confirmation" and db.query(Task).count() == 1
    declined = alice.post(f"/api/activity/{tool['id']}/decision", {"approve": False}).json()
    assert declined["status"] == "declined"
    assert alice.post(f"/api/activity/{tool['id']}/decision", {"approve": True}).status_code == 409
    db.expire_all()
    assert db.query(Task).count() == 1

    tool = ask()
    done = alice.post(f"/api/activity/{tool['id']}/decision", {"approve": True}).json()
    assert done["status"] == "succeeded"
    db.expire_all()
    assert db.query(Task).count() == 0


def test_old_approvals_expire(alice, db):
    task_id = alice.post("/api/tasks", {"title": "Keep"}).json()["id"]
    record = ToolExecution(
        user_id=alice.id,
        tool="delete_task",
        status="needs_confirmation",
        arguments={"id": task_id, "title": ""},
        created_at=utcnow() - timedelta(days=2),
    )
    db.add(record)
    db.commit()
    r = alice.post(f"/api/activity/{record.id}/decision", {"approve": True}).json()
    assert r["status"] == "declined" and len(alice.get("/api/tasks").json()) == 1


def test_provider_failure_is_reported_and_message_kept(alice, model, db):
    model.rounds = [[ProviderError("The AI provider's usage limit was reached.")]]
    r = alice.post("/api/chat", {"text": "hello"})
    assert r.status_code == 502 and "usage limit" in r.json()["detail"]
    assert db.query(Message).one().content == "hello"


def test_no_provider_is_explained(alice, db):
    r = alice.post("/api/chat", {"text": "hello"})
    assert r.status_code == 502 and "API key" in r.json()["detail"]
    assert db.query(UsageDay).count() == 0


def test_daily_limit(alice, admin, model):
    assert (
        admin.patch(f"/api/admin/users/{alice.id}", {"daily_message_limit": 1}).status_code == 200
    )
    model.rounds = [[TextDelta("ok")]]
    assert alice.post("/api/chat", {"text": "1"}).status_code == 200
    assert alice.post("/api/chat", {"text": "2"}).status_code == 429


def test_endless_tool_use_is_cut_off(alice, model):
    model.rounds = [[ToolCall("1", "list_tasks", "{}")] for _ in range(6)] + [[TextDelta("End")]]
    r = alice.post("/api/chat", {"text": "loop"}).json()
    assert r["message"]["content"] == "End" and model.seen[-1]["tools"] == []


def test_long_conversations_are_summarised(alice, model, db):
    c = Conversation(user_id=alice.id, title="Long")
    db.add(c)
    db.flush()
    start = utcnow() - timedelta(hours=1)
    for i in range(30):
        db.add(
            Message(
                user_id=alice.id,
                conversation_id=c.id,
                content=f"m{i} " + "x" * 1000,
                role="user" if i % 2 == 0 else "assistant",
                created_at=start + timedelta(seconds=i),
            )
        )
    db.commit()
    model.rounds = [[TextDelta("They discussed x.")], [TextDelta("ok")]]
    assert asyncio.run(engine.summarise_if_long(alice.id, c.id))
    alice.post("/api/chat", {"text": "next", "conversation_id": c.id})
    seen = model.seen[-1]
    assert "They discussed x." in seen["system"] and len(seen["messages"]) <= 13
    assert len(alice.get(f"/api/conversations/{c.id}").json()["messages"]) == 32


# --- WebSocket ---------------------------------------------------------------------------------


def until(ws, kind):
    seen = []
    while True:
        data = ws.receive_json()
        seen.append(data)
        if data["type"] == kind:
            return data, seen


def test_socket_streams_and_syncs(http, alice, model):
    model.rounds = [[TextDelta("One "), TextDelta("two")]]
    with http.websocket_connect("/api/ws") as phone, http.websocket_connect("/api/ws") as laptop:
        for ws in (phone, laptop):
            ws.send_json({"type": "auth", "token": alice.token})
            assert ws.receive_json()["type"] == "ready"
        phone.send_json({"type": "chat", "text": "count"})
        done, seen = until(phone, "chat.done")
        assert "".join(e["text"] for e in seen if e["type"] == "chat.delta") == "One two"
        assert done["message"]["content"] == "One two"
        change, _ = until(laptop, "changed")
        assert "conversations" in change["entities"]
        alice.post("/api/tasks", {"title": "From the web"})
        while "tasks" not in until(laptop, "changed")[0]["entities"]:
            pass


def test_next_message_is_accepted_while_the_server_tidies_up(http, alice, model, monkeypatch):
    async def slow(*_):
        await asyncio.sleep(1)

    monkeypatch.setattr(engine, "summarise_if_long", slow)
    model.rounds = [[TextDelta("One")], [TextDelta("Two")]]
    with http.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": alice.token})
        ws.receive_json()
        for answer in ("One", "Two"):
            ws.send_json({"type": "chat", "text": "go"})
            event = ws.receive_json()
            while event["type"] not in ("chat.done", "chat.error"):
                event = ws.receive_json()
            assert event["type"] == "chat.done", event
            assert event["message"]["content"] == answer


def test_socket_only_syncs_own_changes(http, alice, bob):
    with http.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": bob.token})
        assert ws.receive_json()["type"] == "ready"
        alice.post("/api/tasks", {"title": "private"})
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"


def test_socket_refuses_strangers(http, alice):
    from starlette.websockets import WebSocketDisconnect

    with http.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": "nope"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with (
        pytest.raises(WebSocketDisconnect),
        http.websocket_connect("/api/ws", headers={"origin": "https://evil.example"}),
    ):
        pass


def test_interrupting_keeps_what_was_said(http, alice, model):
    async def hang():
        await asyncio.sleep(30)

    model.rounds = [[TextDelta("Partial"), hang], [TextDelta("Fine")]]
    with http.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "auth", "token": alice.token})
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "go"})
        started, _ = until(ws, "chat.started")
        until(ws, "chat.delta")
        ws.send_json({"type": "chat.cancel"})
        until(ws, "chat.stopped")
        ws.send_json(
            {"type": "chat", "text": "more", "conversation_id": started["conversation_id"]}
        )
        until(ws, "chat.done")
    messages = alice.get(f"/api/conversations/{started['conversation_id']}").json()["messages"]
    assert [(m["content"], m["status"]) for m in messages][1] == ("Partial", "interrupted")


@pytest.mark.parametrize("ok", [True, False])
def test_desktop_action_reports_the_real_outcome(http, alice, model, ok):
    call = ToolCall("1", "desktop_open_app", '{"name": "Notepad"}')
    model.rounds = [[call], [TextDelta("There.")]]
    with http.websocket_connect("/api/ws") as ws:
        ws.send_json(
            {
                "type": "auth",
                "token": alice.token,
                "client": "desktop",
                "desktop_tools": ["desktop_open_app", "create_task", "made_up"],
            }
        )
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "open notepad"})
        action, _ = until(ws, "desktop.action")
        assert action["arguments"] == {"name": "Notepad"}
        ws.send_json({"type": "desktop.result", "id": action["id"], "ok": ok, "result": "outcome"})
        done, _ = until(ws, "chat.done")
    tool = done["message"]["tools"][0]
    assert tool["status"] == ("succeeded" if ok else "failed") and tool["result"] == "outcome"
    assert "desktop_open_app" in model.seen[0]["tools"]
    assert "desktop_open_url" not in model.seen[0]["tools"]


# --- Providers ----------------------------------------------------------------------------------


def collect(provider, messages=None):
    async def go():
        messages_ = messages or [{"role": "user", "content": "hi"}]
        return [e async for e in provider.stream("sys", messages_, TOOLS)]

    return asyncio.run(go())


TOOLS = [{"name": "t", "description": "d", "schema": {"type": "object", "properties": {}}}]
HISTORY = [
    {"role": "user", "content": "hi"},
    {"role": "assistant", "content": "", "tool_calls": [ToolCall("a", "t", '{"x": 1}')]},
    {"role": "tool", "id": "a", "content": "res"},
]


def sse(*events):
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events)


def test_openai_format():
    def answer(request):
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer k"
        assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool"]
        assert body["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"x": 1}'
        return httpx.Response(
            200,
            text=sse(
                {"choices": [{"delta": {"content": "Hi"}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "c",
                                        "function": {"name": "t", "arguments": '{"a'},
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [{"index": 0, "function": {"arguments": '": 1}'}}]
                            }
                        }
                    ]
                },
                {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
                "[DONE]",
            ),
        )

    p = OpenAICompatible("https://api.test/v1", "k", "m", 5, httpx.MockTransport(answer))
    assert collect(p, HISTORY) == [TextDelta("Hi"), ToolCall("c", "t", '{"a": 1}'), Usage(5, 2)]


def test_anthropic_format():
    def answer(request):
        body = json.loads(request.content)
        assert body["system"] == "sys" and request.headers["x-api-key"] == "k"
        assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
        assert body["messages"][1]["content"][0]["input"] == {"x": 1}
        return httpx.Response(
            200,
            text=sse(
                {"type": "message_start", "message": {"usage": {"input_tokens": 7}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text"}},
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "Hi"},
                },
                {
                    "type": "content_block_start",
                    "index": 1,
                    "content_block": {"type": "tool_use", "id": "c", "name": "t"},
                },
                {
                    "type": "content_block_delta",
                    "index": 1,
                    "delta": {"type": "input_json_delta", "partial_json": '{"a": 1}'},
                },
                {"type": "message_delta", "usage": {"output_tokens": 4}},
            ),
        )

    p = Anthropic("k", "m", 5, httpx.MockTransport(answer))
    assert collect(p, HISTORY) == [TextDelta("Hi"), ToolCall("c", "t", '{"a": 1}'), Usage(7, 4)]


@pytest.mark.parametrize(
    ("status", "words"),
    [(401, "rejected the API key"), (429, "usage limit"), (404, "model"), (503, "problems")],
)
def test_provider_errors_are_readable(status, words):
    transport = httpx.MockTransport(lambda r: httpx.Response(status, text="internal detail"))
    for p in (
        OpenAICompatible("https://x/v1", "k", "m", 5, transport),
        Anthropic("k", "m", 5, transport),
    ):
        with pytest.raises(ProviderError, match=words) as error:
            collect(p)
        assert "internal detail" not in str(error.value)


def test_provider_timeout():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderError, match="too long"):
        collect(OpenAICompatible("https://x/v1", "k", "m", 5, httpx.MockTransport(slow)))


def test_own_key_is_checked_encrypted_and_used(alice, db, monkeypatch):
    from app.models import Integration
    from app.routers import services

    built = []

    class Stub:
        async def stream(self, *a):
            yield TextDelta("OK")

    def fake(provider, key, model, *a, **k):
        built.append(key)
        return Stub()

    monkeypatch.setattr(services, "build", fake)
    monkeypatch.setattr(engine, "build", fake)
    body = {"provider": "groq", "model": "some-model", "api_key": "gsk_private_1234"}
    assert alice.call("PUT", "/api/integrations/llm", json=body).status_code == 204
    row = db.query(Integration).one()
    assert "gsk_private" not in row.secret and row.account == "…1234"
    assert (
        "gsk_private" not in alice.get("/api/integrations").text + alice.get("/api/me/export").text
    )
    assert alice.post("/api/chat", {"text": "hi"}).json()["message"]["content"] == "OK"
    assert built[-1] == "gsk_private_1234"
    body["provider"] = "http://169.254.169.254"
    assert alice.call("PUT", "/api/integrations/llm", json=body).status_code == 422


def test_two_messages_at_once_cannot_beat_the_limit(alice, admin, model):
    admin.patch(f"/api/admin/users/{alice.id}", {"daily_message_limit": 2})
    model.rounds = [[TextDelta("ok")] for _ in range(6)]
    codes = []
    threads = [
        threading.Thread(
            target=lambda: codes.append(alice.post("/api/chat", {"text": "x"}).status_code)
        )
        for _ in range(6)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 200, 429, 429, 429, 429]
