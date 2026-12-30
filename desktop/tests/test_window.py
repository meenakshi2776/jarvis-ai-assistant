"""Drives the real window against the real server with a scripted language model.

Needs BACKEND_PYTHON, an interpreter that has the backend's packages. Skipped without it.
"""

import os
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

from jarvis_desktop.api import Api
from jarvis_desktop.config import ALLOW

PYTHON = os.environ.get("BACKEND_PYTHON")
BACKEND = Path(__file__).resolve().parents[2] / "backend"
URL = "http://127.0.0.1:8200"


def test_window_opens_without_a_server(qt, config, store):
    from jarvis_desktop.window import Window, speakable

    def down(request):
        raise httpx.ConnectError("x")

    store.token = "r"
    window = Window(config, Api("https://x.test", store, httpx.MockTransport(down)))
    window.show()
    window.start()
    spin(qt, lambda: "Offline" in window.status.text() or "reached" in window.notice.text())
    window.say("hello")
    assert "Not connected" in window.notice.text()
    window.shut_down()
    assert speakable("# A\n- **b** [c](https://d.e) `f`") == "A b c f"


def spin(qt, until, seconds=15):
    deadline = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < deadline, "timed out"
        qt.processEvents()
        time.sleep(0.01)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    if not PYTHON:
        pytest.skip("BACKEND_PYTHON is not set")
    env = os.environ | {
        "ENVIRONMENT": "development",
        "DATABASE_URL": f"sqlite:///{tmp_path_factory.mktemp('db')}/t.db",
        "PUBLIC_URL": URL,
        "LLM_PROVIDER": "custom",
        "LLM_BASE_URL": "http://127.0.0.1:9200/v1",
        "LLM_MODEL": "stub",
        "LLM_VISION_MODEL": "stub-sees",
    }
    subprocess.run([PYTHON, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    jobs = [
        subprocess.Popen(
            [PYTHON, "-m", "uvicorn", app, "--port", port, "--log-level", "warning"],
            cwd=BACKEND,
            env=env,
        )
        for app, port in (("tests.stub_llm:app", "9200"), ("app.main:app", "8200"))
    ]
    for _ in range(100):
        try:
            if httpx.get(URL + "/api/health", trust_env=False).is_success:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    yield URL
    [j.terminate() for j in jobs]


def test_whole_app(qt, server, config, store, tmp_path, monkeypatch):
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QLabel

    from jarvis_desktop.widgets import ToolCard
    from jarvis_desktop.window import Window

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    web = httpx.Client(base_url=server, trust_env=False)
    body = {"email": "d@example.com", "password": "desktop password", "display_name": "Dev"}
    web.headers["Authorization"] = (
        "Bearer " + web.post("/api/auth/register", json=body).json()["access_token"]
    )

    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "budget 2030.csv").write_text("x")
    config.folders = [str(folder)]
    api = Api(server, store)
    api.login("d@example.com", "desktop password")
    window = Window(config, api)
    threads = set()
    original = window.show_day
    window.show_day = lambda d: (threads.add(threading.current_thread()), original(d))
    window.show()
    window.start()
    spin(qt, lambda: window.status.text() == "Ready" and "Dev" in window.greeting.text())

    # Something added on the web appears here.
    web.post("/api/tasks", json={"title": "From the web"})
    spin(
        qt,
        lambda: any(
            "From the web" in c.text() for c in window.findChildren(type(window.speak_box))
        ),
    )
    assert threads == {threading.main_thread()}

    # A local action: declined, then allowed. The assistant is told what really happened.
    answers = iter([False, True])
    window.agent.ask = lambda what, detail: next(answers)
    window.say("find files named budget", new=True)
    spin(qt, lambda: window.draft is None)
    assert "declined" in window.draft_text
    window.say("find files named budget")
    spin(qt, lambda: window.draft is None)
    assert window.draft_text == "That's done."
    config.permissions["desktop_find_files"] = ALLOW
    window.say("find files named budget")
    spin(qt, lambda: window.draft is None)
    activity = web.get("/api/activity").json()
    assert [a["status"] for a in activity] == ["succeeded", "succeeded", "failed"]
    assert "budget 2030.csv" in activity[0]["result"]
    assert len(window.agent.history()) == 3

    # The web app cannot use this computer.
    reply = web.post("/api/chat", json={"text": "find files named budget"}).json()["message"]
    assert "not available" in reply["tools"][0]["result"]

    # A photo and a document in one message.
    picture = QPixmap(900, 600)
    picture.fill("#2a7")
    picture.save(str(tmp_path / "leaf.png"))
    (tmp_path / "bad.png").write_text("x")
    window.attach([str(tmp_path / "leaf.png"), str(tmp_path / "bad.png")])
    spin(qt, lambda: not window.uploads)
    assert [d["filename"] for d in window.attached] == ["leaf.jpg"]
    window.say("", new=True)
    spin(qt, lambda: window.draft is None)
    assert window.draft_text == "I can see 1 photo." and not window.attached
    spin(qt, lambda: any(w.accessibleName() == "leaf.jpg" for w in window.findChildren(QLabel)))

    # Deleting needs approval on a card.
    window.say("delete the task")
    spin(qt, lambda: window.draft is None)
    card = next(c for c in window.findChildren(ToolCard) if c.objectName() == "waiting")
    card.decided.emit(
        next(a for a in web.get("/api/activity").json() if a["status"] == "needs_confirmation")[
            "id"
        ],
        True,
    )
    spin(qt, lambda: web.get("/api/tasks").json() == [])

    # Voice: a recording is sent as WAV and the text is asked.
    sent = {}
    real = api.call

    def call(method, path, **kw):
        if "transcribe" in path:
            sent.update(kw)
            return {"text": "my name"}
        return real(method, path, **kw)

    monkeypatch.setattr(api, "call", call)
    import numpy as np

    from jarvis_desktop import voice
    from jarvis_desktop import window as module

    class Stream:
        def __init__(self, cb):
            cb(np.full(1280, 9000, np.int16))

        def stop(self): ...
        def close(self): ...

    monkeypatch.setattr(
        module, "Recorder", lambda *a: voice.Recorder(*a, opener=lambda cb, d: Stream(cb))
    )
    spoken = []
    window.say_aloud = spoken.append
    window.toggle_talk()
    assert window.dial.state == "listening"
    window.toggle_talk()
    spin(qt, lambda: spoken)
    assert spoken == ["Your name is Dev."] and sent["files"]["file"][1][:4] == b"RIFF"

    out = os.environ.get("SCREENSHOT_DIR")
    if out:
        for i, name in ((0, "home"), (1, "chat"), (3, "computer")):
            window.go(i)
            for _ in range(20):
                qt.processEvents()
            window.grab().save(f"{out}/desktop-{name}.png")

    # Signed out elsewhere: the window notices.
    gone = []
    window.signed_out.connect(lambda: gone.append(1))
    for s in web.get("/api/auth/sessions").json():
        if not s["current"]:
            web.delete(f"/api/auth/sessions/{s['id']}")
    api.token = ""
    window.retries = -1
    spin(qt, lambda: gone, 20)
    window.shut_down()
