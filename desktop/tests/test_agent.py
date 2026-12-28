import os
import sys

import pytest

from jarvis_desktop import agent as module
from jarvis_desktop.agent import Agent
from jarvis_desktop.config import ALLOW, ASK, OFF, Config, valid_server


@pytest.fixture
def setup(config, tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    (folder / "deep").mkdir(parents=True)
    (folder / "report.pdf").write_text("x")
    (folder / "deep" / "Report old.txt").write_text("x")
    (folder / "setup.exe").write_text("x")
    (tmp_path / "private.txt").write_text("secret")
    config.folders = [str(folder)]
    config.apps = {"Notes": sys.executable}
    asked, opened, clip = [], [], {"text": "copied"}
    monkeypatch.setattr(module, "_launch", lambda p: opened.append(p))
    monkeypatch.setattr(module.webbrowser, "open", lambda u: opened.append(u) or True)
    a = Agent(
        config,
        lambda what, detail: asked.append((what, detail)) or True,
        lambda: clip["text"],
        lambda t: clip.update(text=t),
    )
    a.asked, a.opened, a.clip, a.folder, a.outside = asked, opened, clip, folder, tmp_path
    return a


def test_ask_allow_and_off(setup):
    url = {"url": "https://example.com"}
    assert setup.perform("desktop_open_url", url)[0] and len(setup.asked) == 1
    setup.config.permissions["desktop_open_url"] = ALLOW
    assert setup.perform("desktop_open_url", url)[0] and len(setup.asked) == 1
    setup.config.permissions["desktop_open_url"] = OFF
    ok, result = setup.perform("desktop_open_url", url)
    assert not ok and "turned off" in result and len(setup.opened) == 2
    assert "desktop_open_url" not in setup.offered()


def test_declining_stops_the_action(setup):
    setup.ask = lambda *_: False
    ok, result = setup.perform("desktop_open_url", {"url": "https://example.com"})
    assert not ok and "declined" in result and not setup.opened


@pytest.mark.parametrize(
    "name", ["run_shell", "open_app", "__init__", "perform", "desktop_delete_file"]
)
def test_unknown_actions_do_nothing(setup, name):
    assert setup.perform(name, {"command": "calc"})[0] is False


def test_bad_arguments_fail_cleanly(setup):
    ok, result = setup.perform("desktop_open_url", {"wrong": 1})
    assert not ok and "not valid" in result


@pytest.mark.parametrize(
    "url",
    ["file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ms-settings:", "C:\\x.exe"],
)
def test_only_web_addresses(setup, url):
    assert not setup.perform("desktop_open_url", {"url": url})[0]
    assert not setup.opened and not setup.asked


def test_files_stay_inside_permitted_folders(setup):
    good = setup.folder / "report.pdf"
    assert setup.perform("desktop_open_path", {"path": str(good)})[0]
    assert str(setup.opened[0]) == str(good.resolve())
    for bad in (
        setup.outside / "private.txt",
        setup.folder / ".." / "private.txt",
        "/etc/passwd",
        setup.folder / "missing.pdf",
        setup.folder / "setup.exe",
    ):
        assert not setup.perform("desktop_open_path", {"path": str(bad)})[0], bad
    assert len(setup.opened) == 1


@pytest.mark.skipif(os.name == "nt", reason="creating links needs administrator rights on Windows")
def test_links_cannot_lead_out(setup):
    (setup.folder / "link.txt").symlink_to(setup.outside / "private.txt")
    ok, result = setup.perform("desktop_open_path", {"path": str(setup.folder / "link.txt")})
    assert not ok and "outside" in result


def test_find_files(setup):
    ok, found = setup.perform("desktop_find_files", {"name": "report"})
    assert ok and len(found) == 2
    assert not any(
        "private" in f["path"] for f in setup.perform("desktop_find_files", {"name": ".txt"})[1]
    )


def test_apps_only_from_the_list(setup, monkeypatch):
    started = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda a: started.append(a))
    monkeypatch.setattr(module.os, "startfile", lambda p: started.append([p]), raising=False)
    assert setup.perform("desktop_open_app", {"name": "notes"})[0]
    assert started == [[sys.executable]]
    ok, result = setup.perform("desktop_open_app", {"name": "cmd.exe /c del"})
    assert not ok and "Notes" in result and len(started) == 1


def test_clipboard_and_system(setup):
    assert setup.perform("desktop_read_clipboard", {}) == (True, "copied")
    setup.perform("desktop_write_clipboard", {"text": "very private"})
    assert setup.clip["text"] == "very private"
    ok, info = setup.perform("desktop_system_info", {})
    assert ok and info["memory_total_gb"] > 0
    history = setup.history()
    assert [h["ok"] for h in history] == [True, True, True]
    assert "very private" not in str(history)


def test_nothing_is_offered_without_apps_or_folders(config):
    offered = Agent(config, lambda *_: False).offered()
    assert not {"desktop_open_app", "desktop_open_path", "desktop_find_files"} & set(offered)


def test_config_round_trip_and_damage(tmp_path):
    path = tmp_path / "s.json"
    c = Config(path)
    c.permissions["desktop_open_url"], c.apps["X"] = OFF, "/x"
    c.save()
    assert Config(path).permissions["desktop_open_url"] == OFF and Config(path).apps == {"X": "/x"}
    path.write_text('{"permissions": {"desktop_open_app": "yes please", "made_up": "allow"}}')
    assert Config(path).permissions["desktop_open_app"] == ASK
    assert "made_up" not in Config(path).permissions
    path.write_text("{broken")
    assert Config(path).permissions["desktop_open_app"] == ASK


def test_server_must_be_encrypted():
    assert valid_server("https://a.example") and valid_server("http://localhost:8000")
    assert not valid_server("http://a.example") and not valid_server("")
