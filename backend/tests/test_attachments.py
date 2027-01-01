import base64
import io
import zipfile

import pytest
from PIL import Image

from app.ai.providers import (
    Anthropic,
    OpenAICompatible,
    ProviderError,
    TextDelta,
    ThinkingFilter,
)
from app.config import get_settings
from app.models import Document, Message


@pytest.fixture(autouse=True)
def vision(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_vision_model", "sees")


def picture(size=(40, 30), kind="PNG", **save):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, kind, **save)
    return out.getvalue()


def add(who, name, data):
    r = who.post("/api/documents", files={"file": (name, data)})
    assert r.status_code == 201, r.text
    return r.json()


def office(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in files.items():
            z.writestr(name.replace("__", "/") + ".xml", body)
    return out.getvalue()


def test_photo_is_resized_and_loses_its_location(alice, db):
    exif = Image.Exif()
    exif[0x010E] = "taken at home"
    exif[0x0112] = 6  # rotated a quarter turn
    r = add(alice, "holiday.png", picture((3000, 1000), "JPEG", exif=exif))
    assert (r["filename"], r["content_type"]) == ("holiday.jpg", "image/jpeg")
    stored = db.get(Document, r["id"]).data
    with Image.open(io.BytesIO(stored)) as image:
        assert image.size == (533, 1600) and not image.getexif()
    assert b"taken at home" not in stored


@pytest.mark.parametrize("data", [b"not a photo", picture()[:60], b"<svg onload=alert(1)/>"])
def test_bad_photos_are_refused(alice, data):
    assert alice.post("/api/documents", files={"file": ("a.png", data)}).status_code == 422


def test_office_files(alice):
    w = 'xmlns:w="w"'
    word = office(
        word__document=f"<w:d {w}><w:p><w:r><w:t>Dear </w:t></w:r><w:r><w:t>Asha</w:t></w:r></w:p></w:d>"
    )
    slides = {f"ppt__slides__slide{n}": f"<s><p><t>Slide {n}</t></p></s>" for n in (1, 2, 10)}
    sheet = office(
        xl__sharedStrings="<sst><si><t>Rent</t></si></sst>",
        xl__worksheets__sheet1='<w><row><c t="s"><v>0</v></c><c><v>12000</v></c></row></w>',
    )
    assert add(alice, "letter.docx", word)["pages"] == 1
    assert add(alice, "deck.pptx", office(**slides))["pages"] == 3
    add(alice, "budget.xlsx", sheet)
    from app.db import SessionLocal
    from app.models import DocumentChunk

    with SessionLocal() as db:
        text = [c.content for c in db.query(DocumentChunk)]
    assert "Dear Asha" in text and "Rent | 12000" in text and "Slide 10" in text
    bomb = office(word__document='<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')
    assert alice.post("/api/documents", files={"file": ("x.docx", bomb)}).status_code == 422
    assert alice.post("/api/documents", files={"file": ("x.docx", b"PK")}).status_code == 422


def test_photo_reaches_the_model_and_follow_ups(alice, model):
    photo = add(alice, "cat.png", picture())
    model.rounds = [[TextDelta("A cat.")]] * 6
    first = alice.post("/api/chat", {"text": "What is this?", "attachments": [photo["id"]]}).json()
    sent = model.seen[0]["messages"][-1]
    assert base64.b64decode(sent["images"][0])[:3] == b"\xff\xd8\xff"
    assert "cat.jpg" in sent["content"] and "Do not guess" in model.seen[0]["system"]
    c = first["conversation_id"]
    alice.post("/api/chat", {"text": "What colour?", "conversation_id": c})
    assert model.seen[1]["messages"][0]["images"] and "images" not in model.seen[1]["messages"][-1]
    for _ in range(3):
        alice.post("/api/chat", {"text": "And something else", "conversation_id": c})
    assert not any(m.get("images") for m in model.seen[-1]["messages"])
    assert "Do not guess" not in model.seen[-1]["system"]  # no longer the subject
    shown = alice.get(f"/api/conversations/{c}").json()["messages"][0]["attachments"]
    assert shown == [{"id": photo["id"], "filename": "cat.jpg", "content_type": "image/jpeg"}]
    alice.delete(f"/api/documents/{photo['id']}")
    assert alice.get(f"/api/conversations/{c}").json()["messages"][0]["attachments"] == shown


def test_document_text_is_sent_without_a_question(alice, model):
    doc = add(alice, "notes.txt", b"The gate code is 4411. " * 900)
    model.rounds = [[TextDelta("ok")]]
    r = alice.post("/api/chat", {"attachments": [doc["id"]]})
    assert r.status_code == 200
    sent = model.seen[0]["messages"][-1]["content"]
    assert "4411" in sent and "start only" in sent and len(sent) < 9000
    assert "read_document" in model.seen[0]["tools"]
    assert alice.get("/api/conversations").json()[0]["title"] == "notes.txt"


def test_attachments_of_others_are_refused(alice, bob, model, db):
    secret = add(alice, "secret.png", picture())
    r = bob.post("/api/chat", {"text": "read it", "attachments": [secret["id"]]})
    assert r.status_code == 502 and "no longer exists" in r.json()["detail"]
    assert model.seen == [] and db.query(Message).count() == 0


def test_limits(alice, model):
    photos = [add(alice, f"{n}.png", picture())["id"] for n in range(4)]
    r = alice.post("/api/chat", {"text": "x", "attachments": photos})
    assert "up to 3 photos" in r.json()["detail"]
    assert alice.post("/api/chat", {"text": "x", "attachments": ["a"] * 6}).status_code == 422
    assert "Write a message" in alice.post("/api/chat", {"text": " "}).json()["detail"]


def test_photos_use_the_photo_model(alice, db, monkeypatch):
    from app.ai import engine

    s = get_settings()
    monkeypatch.setattr(s, "llm_provider", "groq")
    monkeypatch.setattr(s, "llm_model", "reads")
    assert engine.provider_for(db, alice.id).model == "reads"
    assert engine.provider_for(db, alice.id, True).model == "sees"
    monkeypatch.setattr(s, "llm_vision_model", "")
    with pytest.raises(ProviderError, match="not set up"):
        engine.provider_for(db, alice.id, True)


def test_a_model_that_cannot_see_is_explained(alice, model):
    photo = add(alice, "a.png", picture())["id"]
    model.rounds = [[ProviderError("refused", 400)]]
    r = alice.post("/api/chat", {"text": "?", "attachments": [photo]})
    assert "may not support photos" in r.json()["detail"]


def test_provider_formats():
    messages = [{"role": "user", "content": "hi", "images": ["QUJD"]}]
    openai = OpenAICompatible._messages("s", messages)[1]["content"]
    assert openai[1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"
    claude = Anthropic._messages(messages)[0]["content"]
    assert claude[1]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}


@pytest.mark.parametrize(
    ("parts", "shown"),
    [
        (["<th", "ink>secret", " plan</thi", "nk>\n\nHello", " you"], "Hello you"),
        (["Hel", "lo"], "Hello"),
        (["<", "b>"], "<b>"),
        (["<"], "<"),
    ],
)
def test_thinking_is_hidden(parts, shown):
    f = ThinkingFilter()
    assert "".join(f.feed(p) for p in parts) + f.rest() == shown


def test_photos_are_answered_with_less_randomness():
    import asyncio
    import json

    import httpx

    from app.ai.providers import build

    bodies = []

    def answer(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, text="data: [DONE]\n\n")

    async def ask(provider, **extra):
        provider.transport = httpx.MockTransport(answer)
        async for _ in provider.stream("s", [{"role": "user", "content": "x", **extra}], []):
            pass

    asyncio.run(ask(build("groq", "k", "m"), images=["QUJD"]))
    asyncio.run(ask(build("groq", "k", "m")))
    asyncio.run(ask(build("openai", "k", "m"), images=["QUJD"]))
    assert [b.get("temperature") for b in bodies] == [0.2, None, None]


def test_small_screenshots_are_enlarged(alice, db):
    r = add(alice, "small.png", picture((700, 200)))
    with Image.open(io.BytesIO(db.get(Document, r["id"]).data)) as image:
        assert image.size == (1600, 457)


@pytest.mark.parametrize(("wait", "answered"), [(3, True), (600, False), (0, False)])
def test_short_provider_limits_are_waited_out(alice, model, monkeypatch, wait, answered):
    from app.ai import engine

    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(engine.asyncio, "sleep", sleep)
    model.rounds = [[ProviderError("limit", 429, wait)], [TextDelta("Ten.")]]
    r = alice.post("/api/chat", {"text": "How many?"})
    assert (r.status_code == 200) is answered and slept == ([3.5] if answered else [])


def test_waiting_time_is_read_from_the_provider():
    import asyncio

    import httpx

    reply = httpx.Response(429, headers={"retry-after": "7"})
    p = OpenAICompatible("https://x/v1", "k", "m", 5, httpx.MockTransport(lambda r: reply))

    async def ask():
        async for _ in p.stream("s", [{"role": "user", "content": "x"}], []):
            pass

    with pytest.raises(ProviderError) as error:
        asyncio.run(ask())
    assert (error.value.status, error.value.retry_after) == (429, 7)


def test_photo_questions_carry_fewer_tools(alice, model):
    photo = add(alice, "a.png", picture())["id"]
    model.rounds = [[TextDelta("ok")], [TextDelta("ok")]]
    c = alice.post("/api/chat", {"text": "x", "attachments": [photo]}).json()["conversation_id"]
    alice.post("/api/chat", {"text": "now delete a task", "conversation_id": c})
    assert set(model.seen[0]["tools"]) == {"create_reminder", "create_task", "remember"}
    assert "delete_task" in model.seen[1]["tools"] and model.seen[1]["messages"][0]["images"]
