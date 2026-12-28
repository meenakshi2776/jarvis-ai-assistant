"""Settings kept on this computer. Tokens are not here: they go to Windows Credential Manager."""

import json
import os
import sys
from pathlib import Path

ASK, ALLOW, OFF = "ask", "allow", "off"

DEFAULT_PERMISSIONS = {
    "desktop_open_app": ASK,
    "desktop_open_url": ASK,
    "desktop_open_path": ASK,
    "desktop_find_files": ASK,
    "desktop_system_info": ALLOW,
    "desktop_read_clipboard": ASK,
    "desktop_write_clipboard": ASK,
}


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    path = Path(base) / "JARVIS AI"
    path.mkdir(parents=True, exist_ok=True)
    return path


def built_in_server() -> str:
    """The build writes the server's address next to the program."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    file = root / "server.txt"
    return file.read_text().strip() if file.is_file() else ""


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "settings.json"
        self.server = os.environ.get("JARVIS_SERVER_URL") or built_in_server()
        self.permissions = dict(DEFAULT_PERMISSIONS)
        self.apps: dict[str, str] = {}
        self.folders: list[str] = []
        self.microphone: int | None = None
        try:
            saved = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.server = self.server or saved.get("server", "")
        for name, value in saved.get("permissions", {}).items():
            if name in self.permissions and value in (ASK, ALLOW, OFF):
                self.permissions[name] = value
        self.apps.update({str(k): str(v) for k, v in saved.get("apps", {}).items()})
        self.folders = [str(f) for f in saved.get("folders", [])]
        self.microphone = saved.get("microphone")

    def save(self) -> None:
        data = {
            "server": self.server,
            "permissions": self.permissions,
            "apps": self.apps,
            "folders": self.folders,
            "microphone": self.microphone,
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2), "utf-8")
        temporary.replace(self.path)


def valid_server(url: str) -> bool:
    """HTTPS everywhere, except for a server on this same computer during development."""
    return url.startswith("https://") or url.startswith(("http://localhost", "http://127.0.0.1"))
