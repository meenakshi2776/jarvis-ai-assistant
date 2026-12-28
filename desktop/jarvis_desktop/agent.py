"""The local agent: the only code that acts on this computer.

The server can ask for one of the actions below by name. Nothing else can run, there is no shell,
and every request passes the user's own permission settings here, whatever the server says.
"""

import json
import os
import platform
import subprocess
import time
import webbrowser
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from .config import ALLOW, OFF, Config

# Only documents and media. Opening a program or script by path is never allowed.
OPENABLE = set(
    "pdf txt md csv rtf doc docx odt xls xlsx ods ppt pptx odp jpg jpeg png gif webp bmp heic svg "
    "mp3 wav m4a flac ogg mp4 mkv mov avi webm epub zip json log".split()
)
MAX_SCANNED = 200_000
MAX_SECONDS = 15

DESCRIPTIONS = {
    "desktop_open_app": "Open applications from your list",
    "desktop_open_url": "Open websites in your browser",
    "desktop_open_path": "Open documents and folders",
    "desktop_find_files": "Search file names",
    "desktop_system_info": "Read system information",
    "desktop_read_clipboard": "Read the clipboard",
    "desktop_write_clipboard": "Copy text to the clipboard",
}


class Refused(Exception):
    """The action was not carried out. The message goes to the user and the assistant."""


def _launch(path: str) -> None:
    if os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", path])  # noqa: S603, S607


class Agent:
    def __init__(
        self,
        config: Config,
        ask: Callable[[str, str], bool],
        read_clipboard: Callable[[], str] = lambda: "",
        write_clipboard: Callable[[str], None] = lambda text: None,
        history: Path | None = None,
    ):
        self.config, self.ask = config, ask
        self.read_clipboard, self.write_clipboard = read_clipboard, write_clipboard
        self.history_file = history or config.path.with_name("history.jsonl")
        self.actions = {
            "desktop_open_app": self.open_app,
            "desktop_open_url": self.open_url,
            "desktop_open_path": self.open_path,
            "desktop_find_files": self.find_files,
            "desktop_system_info": self.system_info,
            "desktop_read_clipboard": self.clipboard_read,
            "desktop_write_clipboard": self.clipboard_write,
        }

    def offered(self) -> list[str]:
        """Actions that are turned off are not even mentioned to the server."""
        names = [n for n in self.actions if self.config.permissions.get(n, OFF) != OFF]
        if not self.config.apps:
            names = [n for n in names if n != "desktop_open_app"]
        if not self.config.folders:
            names = [n for n in names if n not in ("desktop_open_path", "desktop_find_files")]
        return names

    def perform(self, name: str, arguments: dict) -> tuple[bool, object]:
        detail = ", ".join(str(v) for v in arguments.values())[:300]
        try:
            action = self.actions.get(name)
            permission = self.config.permissions.get(name, OFF)
            if not action or permission == OFF:
                raise Refused("This action is turned off on this computer.")
            check = getattr(self, f"check_{name.removeprefix('desktop_')}", None)
            if check:
                detail = check(**arguments)  # refuse impossible requests before asking
            if permission != ALLOW and not self.ask(DESCRIPTIONS[name], detail):
                raise Refused("The user declined this on the computer.")
            result, ok = action(**arguments), True
        except Refused as exc:
            result, ok = str(exc), False
        except TypeError:
            result, ok = "The request was not valid for this action.", False
        except OSError as exc:
            result, ok = f"Windows could not do this: {exc.strerror or 'unknown error'}.", False
        self._record(name, detail, ok, "" if ok else str(result))
        return ok, result

    def _record(self, name: str, detail: str, ok: bool, problem: str) -> None:
        if name == "desktop_write_clipboard":
            detail = "(text)"  # clipboard text may be private, so it is not logged
        entry = {
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "action": DESCRIPTIONS.get(name, name),
            "detail": detail,
            "ok": ok,
            "problem": problem,
        }
        lines = self.history_lines()[-499:]
        lines.append(json.dumps(entry, ensure_ascii=False))
        self.history_file.write_text("\n".join(lines) + "\n", "utf-8")

    def history_lines(self) -> list[str]:
        try:
            return self.history_file.read_text("utf-8").splitlines()
        except OSError:
            return []

    def history(self) -> list[dict]:
        return [json.loads(line) for line in reversed(self.history_lines()) if line.strip()]

    # --- Applications and websites ---------------------------------------------------------------

    def _app(self, name: str) -> tuple[str, str]:
        for known, path in self.config.apps.items():
            if known.casefold() == name.strip().casefold():
                return known, path
        listed = ", ".join(self.config.apps) or "none yet"
        raise Refused(f"“{name}” is not in the application list. Listed applications: {listed}.")

    def check_open_app(self, name: str) -> str:
        known, path = self._app(name)
        return f"{known} ({path})"

    def open_app(self, name: str) -> str:
        known, path = self._app(name)
        if not Path(path).exists():
            raise Refused(f"{known} was not found at {path}.")
        if os.name == "nt":
            os.startfile(path)  # noqa: S606
        else:
            subprocess.Popen([path])  # noqa: S603
        return f"Opened {known}."

    def check_open_url(self, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise Refused("Only web addresses can be opened.")
        return url

    def open_url(self, url: str) -> str:
        if not webbrowser.open(url):
            raise Refused("No web browser could be opened.")
        return f"Opened {url}."

    # --- Files -----------------------------------------------------------------------------------

    def _permitted(self, path: str) -> Path:
        try:
            target = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            raise Refused("That file or folder was not found.") from None
        # Compared after links are resolved, so a shortcut inside a permitted folder cannot lead out.
        for folder in self.config.folders:
            if target.is_relative_to(Path(folder).resolve()):
                return target
        raise Refused("That location is outside the folders you permitted.")

    def check_open_path(self, path: str) -> str:
        target = self._permitted(path)
        if target.is_file() and target.suffix.lower().lstrip(".") not in OPENABLE:
            raise Refused(f"Files of type “{target.suffix or 'none'}” are not opened, for safety.")
        return str(target)

    def open_path(self, path: str) -> str:
        target = self.check_open_path(path)
        _launch(target)
        return f"Opened {target}."

    def find_files(self, name: str) -> list[dict]:
        wanted, found, scanned = name.casefold(), [], 0
        deadline = time.monotonic() + MAX_SECONDS
        for folder in self.config.folders:
            for root, folders, files in os.walk(folder, followlinks=False):
                folders[:] = [f for f in folders if not f.startswith((".", "$"))]
                for file in files:
                    scanned += 1
                    if wanted in file.casefold():
                        path = Path(root) / file
                        try:
                            info = path.stat()
                        except OSError:
                            continue
                        modified = datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")
                        found.append(
                            {"path": str(path), "modified": modified, "bytes": info.st_size}
                        )
                if len(found) >= 40 or scanned > MAX_SCANNED or time.monotonic() > deadline:
                    return found[:40]
        return found

    # --- This computer ---------------------------------------------------------------------------

    def system_info(self) -> dict:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.home().anchor or "/")
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        gb = 1024**3
        return {
            "system": f"{platform.system()} {platform.release()}",
            "processor_use_percent": psutil.cpu_percent(interval=0.3),
            "memory_free_gb": round(memory.available / gb, 1),
            "memory_total_gb": round(memory.total / gb, 1),
            "disk_free_gb": round(disk.free / gb, 1),
            "disk_total_gb": round(disk.total / gb, 1),
            "battery": f"{battery.percent:.0f}%{', charging' if battery.power_plugged else ''}"
            if battery
            else "none",
        }

    def clipboard_read(self) -> str:
        text = self.read_clipboard()
        if not text:
            raise Refused("There is no text on the clipboard.")
        return text[:15000]

    def clipboard_write(self, text: str) -> str:
        self.write_clipboard(text)
        return "Copied to the clipboard."
