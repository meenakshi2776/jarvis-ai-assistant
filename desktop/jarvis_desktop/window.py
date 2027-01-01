import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDateTime, QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtNetwork import QAbstractSocket
from PySide6.QtWebSockets import QWebSocket
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .agent import DESCRIPTIONS, Agent
from .api import Api, ApiError
from .config import ALLOW, ASK, OFF, Config
from .voice import Recorder, VoiceError, WakeListener
from .widgets import Dial, Message, ToolCard, button, clear, label

MAX_FILES = 5
ATTACHABLE = "jpg jpeg png webp gif pdf docx xlsx pptx txt md csv".split()


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(object)


class Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.setAutoDelete(False)
        self.work, self.signals = work, _Signals()

    def run(self):
        try:
            result = self.work()
        except Exception as exc:
            self.signals.failed.emit(exc)
        else:
            self.signals.done.emit(result)


class Jobs(QObject):
    """Runs blocking work on other threads and delivers the result on the interface thread."""

    def __init__(self, on_error):
        super().__init__()
        self.on_error, self.active = on_error, set()

    def run(self, work, done=None, failed=None):
        job = Job(work)
        self.active.add(job)

        def finish(callback, value):
            self.active.discard(job)
            if callback:
                callback(value)

        # A receiver object makes Qt deliver these on this object's thread.
        job.signals.done.connect(lambda v: finish(done, v), Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(
            lambda e: finish(failed or self.on_error, e), Qt.ConnectionType.QueuedConnection
        )
        QThreadPool.globalInstance().start(job)


def show_time(iso: str) -> str:
    at, now = datetime.fromisoformat(iso).astimezone(), datetime.now().astimezone()
    clock = at.strftime("%I:%M %p").lstrip("0")
    days = (at.date() - now.date()).days
    day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(days, at.strftime("%a %d %b"))
    return f"{day}, {clock}"


def speakable(markdown: str) -> str:
    text = re.sub(r"```.*?(```|$)", " (code is shown on screen) ", markdown, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(?m)^\s*(#{1,6}|[-*+]|>)\s+", "", text)
    return " ".join(re.sub(r"[*_`|]", "", text).split())


def page() -> tuple[QScrollArea, QVBoxLayout]:
    area = QScrollArea()
    area.setWidgetResizable(True)
    body = QWidget()
    body.setObjectName("page")
    box = QVBoxLayout(body)
    box.setContentsMargins(32, 28, 32, 28)
    box.setSpacing(12)
    area.setWidget(body)
    return area, box


class LoginDialog(QDialog):
    def __init__(self, api: Api, jobs: Jobs):
        super().__init__()
        self.api, self.jobs = api, jobs
        self.setWindowTitle("Sign in to JARVIS AI")
        self.setMinimumWidth(400)
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 28, 28, 28)
        box.setSpacing(12)
        box.addWidget(label("Sign in", "title"))
        self.email, self.password = QLineEdit(), QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow("Email", self.email)
        form.addRow("Password", self.password)
        box.addLayout(form)
        self.problem = label("", "error")
        box.addWidget(self.problem)
        self.submit = button("Sign in", self.sign_in, "main")
        self.submit.setDefault(True)
        box.addWidget(self.submit)
        site = QUrl(api.server)
        box.addWidget(
            button(
                "Create an account in the browser", lambda: QDesktopServices.openUrl(site), "quiet"
            )
        )

    def sign_in(self):
        self.submit.setEnabled(False)
        self.problem.setText("")
        email, password = self.email.text().strip(), self.password.text()

        def failed(error):
            self.submit.setEnabled(True)
            self.problem.setText(
                str(error) if isinstance(error, ApiError) else "Something went wrong."
            )

        self.jobs.run(lambda: self.api.login(email, password), lambda _: self.accept(), failed)


class Window(QMainWindow):
    level = Signal(float)
    pause = Signal()
    woke = Signal()
    signed_out = Signal()

    def __init__(self, config: Config, api: Api, icon: QIcon | None = None):
        super().__init__()
        self.config, self.api = config, api
        self.setWindowTitle("JARVIS AI")
        self.setWindowIcon(icon or QIcon())
        self.resize(1080, 760)
        self.jobs = Jobs(self.show_error)
        clipboard = QGuiApplication.clipboard()
        self.agent = Agent(config, self.ask_permission, clipboard.text, clipboard.setText)
        self.me: dict = {}
        self.conversation: str | None = None
        self.draft: Message | None = None
        self.draft_tools: dict[str, dict] = {}
        self.spoken = False
        self.attached: list[dict] = []
        self.uploads = 0
        self.recorder: Recorder | None = None
        self.wake: WakeListener | None = None
        self.speech = None
        self.quitting = False
        self.connected = False
        self.retries = 0

        self.level.connect(lambda v: self.dial.set_level(v))
        self.pause.connect(self.finish_talking)
        self.woke.connect(self.wake_heard)
        self._build()
        self._tray()
        self.socket = QWebSocket()
        self.socket.connected.connect(self._hello)
        self.socket.textMessageReceived.connect(lambda t: self.receive(json.loads(t)))
        self.socket.disconnected.connect(self._dropped)
        self.heartbeat = QTimer(self, interval=25000)
        self.heartbeat.timeout.connect(lambda: self.send({"type": "ping"}))

    # --- Layout ----------------------------------------------------------------------------------

    def _build(self):
        root = QWidget()
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(210)
        column = QVBoxLayout(side)
        column.setContentsMargins(12, 20, 12, 16)
        self.name = label("JARVIS", "heading")
        self.status = label("Connecting", "soft")
        column.addWidget(self.name)
        column.addWidget(self.status)
        column.addSpacing(12)
        self.pages = QStackedWidget()
        self.nav = []
        for i, (title, build) in enumerate(
            [
                ("Home", self._home),
                ("Chat", self._chat),
                ("Tasks", self._tasks),
                ("This computer", self._computer),
                ("Settings", self._settings),
            ]
        ):
            item = button(title, name="nav")
            item.setCheckable(True)
            item.clicked.connect(lambda _=False, i=i: self.go(i))
            column.addWidget(item)
            self.nav.append(item)
            self.pages.addWidget(build())
        column.addStretch()
        row.addWidget(side)
        row.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        self.go(0)
        QShortcut(QKeySequence("Ctrl+Space"), self, self.toggle_talk)
        QShortcut(QKeySequence("Escape"), self, self.interrupt)

    def go(self, index: int):
        self.pages.setCurrentIndex(index)
        for i, item in enumerate(self.nav):
            item.setChecked(i == index)
        if index == 3:
            self.refresh_history()

    def _home(self):
        area, box = page()
        self.greeting = label("", "title")
        box.addWidget(self.greeting)
        row = QHBoxLayout()
        row.setSpacing(32)
        self.dial = Dial()
        self.dial.setMinimumSize(280, 280)
        self.dial.setMaximumSize(360, 360)
        self.dial.clicked.connect(self.toggle_talk)
        row.addWidget(self.dial, 1)
        day = QVBoxLayout()
        day.addWidget(label("Today", "heading"))
        self.day = QVBoxLayout()
        day.addLayout(self.day)
        day.addStretch()
        row.addLayout(day, 1)
        box.addLayout(row)
        ask = QHBoxLayout()
        self.ask = QLineEdit()
        self.ask.setPlaceholderText("Ask anything")
        self.ask.setAccessibleName("Ask")
        submit = lambda: self.say(self.ask.text(), new=True)  # noqa: E731
        self.ask.returnPressed.connect(submit)
        ask.addWidget(self.ask)
        ask.addWidget(button("Send", submit, "main"))
        box.addLayout(ask)
        box.addWidget(label("Press Ctrl+Space to talk while this window is open.", "soft"))
        box.addStretch()
        return area

    def _chat(self):
        body = QWidget()
        body.setObjectName("page")
        box = QVBoxLayout(body)
        box.setContentsMargins(24, 16, 24, 20)
        top = QHBoxLayout()
        self.history = QComboBox()
        self.history.setAccessibleName("Conversation")
        self.history.activated.connect(lambda i: self.open_conversation(self.history.itemData(i)))
        top.addWidget(self.history, 1)
        top.addWidget(button("New", lambda: self.open_conversation(None)))
        top.addWidget(button("Delete", self.delete_conversation))
        box.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        inner = QWidget()
        inner.setObjectName("page")
        self.messages = QVBoxLayout(inner)
        self.messages.setSpacing(18)
        self.messages.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(inner)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda _, high: bar.setValue(high))
        box.addWidget(self.scroll, 1)
        self.notice = label("", "error")
        self.notice.hide()
        box.addWidget(self.notice)
        row = QHBoxLayout()
        self.tray_row = QHBoxLayout()
        box.addLayout(self.tray_row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Message. Press Ctrl+Enter to send.")
        self.input.setAccessibleName("Message")
        self.input.setFixedHeight(76)
        QShortcut(
            QKeySequence("Ctrl+Return"), self.input, lambda: self.say(self.input.toPlainText())
        )
        row.addWidget(button("Attach", self.choose_files))
        row.addWidget(self.input, 1)
        self.talk = button("Talk", self.toggle_talk)
        row.addWidget(self.talk)
        self.submit = button("Send", self._send_or_stop, "main")
        row.addWidget(self.submit)
        box.addLayout(row)
        return body

    def _tasks(self):
        area, box = page()
        box.addWidget(label("Tasks and reminders", "title"))
        self.new_text, self.new_kind, self.new_at = QLineEdit(), QComboBox(), QDateTimeEdit()
        self.new_text.setPlaceholderText("What needs doing?")
        self.new_text.setAccessibleName("New task or reminder")
        self.new_kind.addItems(["Task", "Reminder"])
        self.new_at.setCalendarPopup(True)
        self.new_at.setDisplayFormat("ddd d MMM, HH:mm")
        self.new_at.setDateTime(QDateTime.currentDateTime().addSecs(3600))
        self.new_at.setVisible(False)
        self.new_kind.currentIndexChanged.connect(lambda i: self.new_at.setVisible(i == 1))
        row = QHBoxLayout()
        row.addWidget(self.new_text, 1)
        row.addWidget(self.new_kind)
        row.addWidget(self.new_at)
        row.addWidget(button("Add", self.add_item, "main"))
        box.addLayout(row)
        self.task_list, self.reminder_list = QVBoxLayout(), QVBoxLayout()
        box.addWidget(label("Tasks", "heading"))
        box.addLayout(self.task_list)
        box.addWidget(label("Reminders", "heading"))
        box.addLayout(self.reminder_list)
        box.addStretch()
        return area

    def _computer(self):
        area, box = page()
        box.addWidget(label("This computer", "title"))
        box.addWidget(
            label(
                "Choose what the assistant may do here. These settings stay on this computer, and the "
                "assistant can only use them while you chat from this app.",
                "soft",
            )
        )
        form = QFormLayout()
        for name, text in DESCRIPTIONS.items():
            choice = QComboBox()
            for word, value in (("Ask every time", ASK), ("Allow", ALLOW), ("Off", OFF)):
                choice.addItem(word, value)
            choice.setCurrentIndex(choice.findData(self.config.permissions[name]))
            choice.setAccessibleName(text)
            choice.activated.connect(
                lambda _, n=name, c=choice: self.change(self.config.permissions, n, c.currentData())
            )
            form.addRow(label(text), choice)
        box.addLayout(form)
        self.apps, self.folders = QListWidget(), QListWidget()
        for title, hint, widget, add in (
            ("Applications", "The assistant can open only these.", self.apps, self.add_app),
            (
                "Folders",
                "The assistant can search and open documents only inside these.",
                self.folders,
                self.add_folder,
            ),
        ):
            box.addWidget(label(title, "heading"))
            box.addWidget(label(hint, "soft"))
            widget.setMaximumHeight(120)
            widget.setAccessibleName(title)
            box.addWidget(widget)
            row = QHBoxLayout()
            row.addWidget(button("Add", add))
            row.addWidget(button("Remove selected", lambda w=widget: self.remove_selected(w)))
            row.addStretch()
            box.addLayout(row)
        self.fill_lists()
        box.addWidget(label("History", "heading"))
        self.actions = QVBoxLayout()
        box.addLayout(self.actions)
        box.addStretch()
        return area

    def _settings(self):
        area, box = page()
        box.addWidget(label("Settings", "title"))
        self.account = label("", "soft")
        box.addWidget(self.account)
        self.wake_box = QCheckBox("Listen for “Hey Jarvis” while this app is running")
        self.wake_box.clicked.connect(self.set_wake)
        box.addWidget(self.wake_box)
        box.addWidget(
            label(
                "The phrase is recognised on this computer and the sound is not stored. The recogniser's "
                "model is downloaded the first time, and is licensed for non-commercial use."
                if WakeListener.installed()
                else "The wake phrase component is not part of this installation. Press Ctrl+Space to talk.",
                "soft",
            )
        )
        self.speak_box = QCheckBox("Read every answer aloud")
        self.speak_box.clicked.connect(
            lambda on: self.save("/api/me/assistant", {"speak_replies": on})
        )
        box.addWidget(self.speak_box)
        row = QHBoxLayout()
        row.addWidget(
            button(
                "All settings in the browser",
                lambda: QDesktopServices.openUrl(QUrl(self.api.server + "/settings")),
            )
        )
        row.addWidget(button("Sign out", self.sign_out))
        row.addStretch()
        box.addLayout(row)
        box.addStretch()
        return area

    def _tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu()
        menu.addAction("Open JARVIS AI", self.bring_up)
        menu.addAction("Quit", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda why: self.bring_up() if why == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        self.tray.show()

    def bring_up(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit(self):
        self.quitting = True
        self.close()
        QGuiApplication.quit()

    def closeEvent(self, event):
        # Keeps reminders and the wake phrase working. Quit is in the tray menu.
        if not self.quitting and self.tray.isVisible() and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            return
        self.shut_down()
        event.accept()

    def shut_down(self):
        self.quitting = True
        self.heartbeat.stop()
        self.stop_wake()
        if self.recorder:
            self.recorder.stream.close()
            self.recorder = None
        self.socket.close()

    def show_error(self, error):
        if isinstance(error, ApiError) and error.status == 401:
            return self.signed_out.emit()
        known = isinstance(error, ApiError | VoiceError)
        self.show_notice(str(error) if known else "Something went wrong. Try again.")

    def show_notice(self, text: str):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        if text and self.pages.currentIndex() != 1:
            self.tray.showMessage("JARVIS AI", text)
            self.status.setText(text)

    # --- Connection ------------------------------------------------------------------------------

    def start(self):
        self.refresh(["settings", "tasks", "reminders", "conversations"])
        self.connect_live()

    def connect_live(self):
        def go(token):
            self._token = token
            url = re.sub(r"^http", "ws", self.api.server) + "/api/ws"
            self.socket.open(QUrl(url))

        self.jobs.run(self.api.access_token, go, self._no_token)

    def _no_token(self, error):
        if isinstance(error, ApiError) and error.status == 401:
            return self.signed_out.emit()
        self._dropped()

    def _hello(self):
        self.send(
            {
                "type": "auth",
                "token": self._token,
                "client": "desktop",
                "desktop_tools": self.agent.offered(),
            }
        )
        self._token = ""

    def _dropped(self):
        was, self.connected = self.connected, False
        self.heartbeat.stop()
        if self.quitting:
            return
        self.status.setText("Offline, reconnecting")
        if was and self.draft:
            self.finish_draft()
            self.show_notice("The connection dropped. Reopen the conversation to see the answer.")
        self.retries += 1
        QTimer.singleShot(min(30000, 1000 * 2**self.retries), self._retry)

    def _retry(self):
        idle = self.socket.state() == QAbstractSocket.SocketState.UnconnectedState
        if not self.quitting and idle:
            self.connect_live()

    def reconnect(self):
        """The list of permitted actions is part of the greeting, so changing it needs a new one."""
        if self.connected:
            self.retries = -1
            self.socket.close()

    def send(self, payload: dict):
        self.socket.sendTextMessage(json.dumps(payload))

    def receive(self, event: dict):
        kind = event["type"]
        if kind == "ready":
            self.connected, self.retries = True, 0
            self.status.setText("Ready")
            self.heartbeat.start()
            self.refresh(["settings", "tasks", "reminders", "conversations"])
        elif kind == "changed":
            self.refresh(event["entities"])
        elif kind == "desktop.action":
            self.act(event)
        elif kind.startswith("chat.") and self.draft:
            self.chat_event(kind, event)

    def act(self, event: dict):
        name, arguments = event["tool"], event["arguments"]

        # Searching can take seconds; the rest is instant or needs the interface thread.
        def done(outcome):
            ok, result = outcome
            self.send({"type": "desktop.result", "id": event["id"], "ok": ok, "result": result})
            self.refresh_history()

        slow = name == "desktop_find_files" and self.config.permissions[name] == ALLOW
        if slow:
            self.jobs.run(lambda: self.agent.perform(name, arguments), done)
        else:
            done(self.agent.perform(name, arguments))

    def ask_permission(self, what: str, detail: str) -> bool:
        self.bring_up()
        box = QMessageBox(self)
        box.setWindowTitle("JARVIS AI")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Allow this once?\n\n{what}")
        box.setInformativeText(detail)
        allow = box.addButton("Allow", QMessageBox.ButtonRole.AcceptRole)
        decline = box.addButton("Decline", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(decline)
        QTimer.singleShot(60000, box, box.reject)  # the server stops waiting soon after
        box.exec()
        return box.clickedButton() is allow

    # --- Data ------------------------------------------------------------------------------------

    def refresh(self, entities: list[str]):
        if "settings" in entities:
            self.jobs.run(lambda: self.api.get("/api/me"), self.show_me)
        if {"tasks", "reminders", "settings"} & set(entities):
            self.jobs.run(lambda: self.api.get("/api/me/today"), self.show_day)
            self.jobs.run(lambda: self.api.get("/api/tasks"), self.show_tasks)
            self.jobs.run(lambda: self.api.get("/api/reminders"), self.show_reminders)
        if "conversations" in entities:
            self.jobs.run(lambda: self.api.get("/api/conversations?limit=50"), self.show_history)
        if "notifications" in entities:
            self.jobs.run(lambda: self.api.get("/api/notifications"), self.show_notifications)

    def show_notifications(self, items):
        recent = datetime.now(UTC) - timedelta(minutes=2)
        seen = getattr(self, "announced", set())
        for item in items:
            if item["id"] not in seen and datetime.fromisoformat(item["created_at"]) > recent:
                self.tray.showMessage(item["title"], item["body"] or "JARVIS AI")
        self.announced = {i["id"] for i in items}

    def show_me(self, me: dict):
        self.me = me
        a = me["assistant"]
        hour = datetime.now().hour
        part = "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening"
        self.greeting.setText(a["greeting"] or f"Good {part}, {me['profile']['display_name']}")
        self.name.setText(a["name"])
        self.ask.setPlaceholderText(f"Ask {a['name']} anything")
        self.account.setText(f"Signed in as {me['email']} at {self.api.server}")
        self.speak_box.setChecked(a["speak_replies"])
        self.wake_box.setChecked(a["wake_enabled"])
        self.wake_box.setEnabled(WakeListener.installed())
        if a["wake_enabled"] and not self.wake and WakeListener.installed():
            self.start_wake()
        elif not a["wake_enabled"]:
            self.stop_wake()

    def show_day(self, day: dict):
        clear(self.day)
        rows, marks = [("Overdue", t["title"]) for t in day["overdue"]], []
        timed = [(t["due_at"], t["title"], "task") for t in day["tasks"] if t["due_at"]]
        timed += [(r["remind_at"], r["text"], "reminder") for r in day["reminders"]]
        for at, text, kind in sorted(timed):
            local = datetime.fromisoformat(at).astimezone()
            marks.append(((local.hour * 60 + local.minute) / 1440, kind))
            rows.append((local.strftime("%I:%M %p").lstrip("0"), text))
        for when, text in rows:
            self.day.addWidget(label(f"{when}   {text}"))
        if not rows:
            self.day.addWidget(label("Nothing is due today.", "soft"))
        self.dial.marks = marks
        self.dial.update()

    def show_tasks(self, tasks: list):
        clear(self.task_list)
        for task in [t for t in tasks if t["status"] != "done"]:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            check = QCheckBox(task["title"])
            check.clicked.connect(
                lambda _, i=task["id"]: self.save(f"/api/tasks/{i}", {"status": "done"})
            )
            line.addWidget(check, 1)
            if task["due_at"]:
                line.addWidget(label(show_time(task["due_at"]), "soft", wrap=False))
            line.addWidget(
                button(
                    "Delete",
                    lambda t=task: self.remove(f"/api/tasks/{t['id']}", t["title"]),
                    "quiet",
                )
            )
            self.task_list.addWidget(row)
        if not self.task_list.count():
            self.task_list.addWidget(label("No open tasks.", "soft"))

    def show_reminders(self, reminders: list):
        clear(self.reminder_list)
        for r in [r for r in reminders if r["status"] == "scheduled"]:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(label(r["text"]), 1)
            line.addWidget(label(show_time(r["remind_at"]), "soft", wrap=False))
            line.addWidget(
                button(
                    "Delete",
                    lambda r=r: self.remove(f"/api/reminders/{r['id']}", r["text"]),
                    "quiet",
                )
            )
            self.reminder_list.addWidget(row)
        if not self.reminder_list.count():
            self.reminder_list.addWidget(label("No reminders are set.", "soft"))

    def save(self, path: str, body: dict):
        self.jobs.run(lambda: self.api.call("PATCH", path, json=body))

    def remove(self, path: str, name: str):
        yes = QMessageBox.StandardButton.Yes
        if (
            QMessageBox.question(
                self, "Delete this?", f"“{name}” will be deleted from all your devices."
            )
            == yes
        ):
            self.jobs.run(lambda: self.api.call("DELETE", path))

    def add_item(self):
        text = self.new_text.text().strip()
        if not text:
            return self.new_text.setFocus()
        if self.new_kind.currentIndex() == 0:
            path, body = "/api/tasks", {"title": text}
        else:
            at = self.new_at.dateTime().toUTC().toString(Qt.DateFormat.ISODate)
            path, body = "/api/reminders", {"text": text, "remind_at": at}

        def failed(error):
            QMessageBox.warning(self, "Not saved", str(error))

        self.jobs.run(
            lambda: self.api.call("POST", path, json=body), lambda _: self.new_text.clear(), failed
        )

    # --- Chat ------------------------------------------------------------------------------------

    def show_history(self, conversations: list):
        self.history.blockSignals(True)
        self.history.clear()
        self.history.addItem("New conversation", None)
        for c in conversations:
            self.history.addItem(c["title"], c["id"])
        self.history.setCurrentIndex(max(0, self.history.findData(self.conversation)))
        self.history.blockSignals(False)

    def open_conversation(self, conversation_id: str | None):
        if self.draft:
            return self.show_notice("Wait for the answer, or stop it first.")
        self.conversation = conversation_id
        clear(self.messages)
        self.show_notice("")
        if conversation_id is None:
            return self.history.setCurrentIndex(0)

        def show(detail):
            for m in detail["messages"]:
                self.add_message(m["role"], m["content"], m["tools"], m["attachments"])

        self.jobs.run(lambda: self.api.get(f"/api/conversations/{conversation_id}"), show)

    def delete_conversation(self):
        if self.conversation and not self.draft:
            self.remove(f"/api/conversations/{self.conversation}", self.history.currentText())
            self.open_conversation(None)

    # --- Photos and files ------------------------------------------------------------------------

    def choose_files(self):
        kinds = " ".join(f"*.{k}" for k in ATTACHABLE)
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Attach", "", f"Photos and documents ({kinds})"
        )
        self.attach(paths)

    def attach(self, paths: list[str]):
        for path in paths:
            if len(self.attached) + self.uploads >= MAX_FILES:
                return self.show_notice(f"You can attach up to {MAX_FILES} files.")
            self.uploads += 1

            def upload(path=Path(path)):
                if path.stat().st_size > 10 * 1024 * 1024:
                    raise ApiError(f"{path.name} is larger than 10 MB.")
                files = {"file": (path.name, path.read_bytes())}
                return self.api.call("POST", "/api/documents", files=files)

            def done(document):
                self.uploads -= 1
                self.attached.append(document)
                self.show_attached()

            def failed(error):
                self.uploads -= 1
                self.show_attached()
                self.show_error(error)

            self.jobs.run(upload, done, failed)
        self.show_attached()

    def detach(self, document: dict):
        self.attached.remove(document)
        self.show_attached()
        self.jobs.run(lambda: self.api.call("DELETE", f"/api/documents/{document['id']}"))

    def show_attached(self):
        clear(self.tray_row)
        for d in self.attached:
            self.tray_row.addWidget(button(f"{d['filename']}  ✕", lambda d=d: self.detach(d)))
        if self.uploads:
            self.tray_row.addWidget(label("Uploading", "soft", wrap=False))
        self.tray_row.addStretch()

    def show_photo(self, message: Message, file: dict):
        def done(data):
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                message.add_photo(pixmap, file["filename"])

        def failed(_):
            message.add_file(f"{file['filename']} was deleted")

        path = f"/api/documents/{file['id']}/file"
        self.jobs.run(lambda: self.api.call("GET", path, raw=True), done, failed)

    def add_message(self, role: str, text: str, tools=(), files=()) -> Message:
        message = Message(role, text, QGuiApplication.clipboard().setText)
        message.body.linkActivated.connect(self.open_link)
        message.speak.connect(self.say_aloud)
        self.fill_tools(message, tools)
        for file in files:
            if file["content_type"].startswith("image/"):
                self.show_photo(message, file)
            else:
                message.add_file(file["filename"])
        self.messages.addWidget(message)
        return message

    def open_link(self, url: str):
        if url.startswith(("https://", "http://")):
            QDesktopServices.openUrl(QUrl(url))

    def fill_tools(self, message: Message, tools):
        clear(message.tools)
        for tool in tools:
            card = ToolCard(tool)
            card.decided.connect(
                lambda i, yes, m=message, all_=list(tools): self.decide(m, all_, i, yes)
            )
            message.tools.addWidget(card)

    def decide(self, message: Message, tools: list, execution_id: str, approve: bool):
        def done(tool):
            self.fill_tools(message, [tool if t["id"] == tool["id"] else t for t in tools])

        path = f"/api/activity/{execution_id}/decision"
        self.jobs.run(lambda: self.api.call("POST", path, json={"approve": approve}), done)

    def _send_or_stop(self):
        if self.draft:
            self.send({"type": "chat.cancel"})
        else:
            self.say(self.input.toPlainText())

    def say(self, text: str, spoken=False, new=False):
        text = text.strip()
        files = list(self.attached)
        if self.draft or not (text or files):
            return
        if self.uploads:
            return self.show_notice("Wait for the upload to finish, then send again.")
        if not self.connected:
            return self.show_notice("Not connected yet. Try again in a moment.")
        self.go(1)
        if new:
            self.conversation = None
            clear(self.messages)
        self.silence()
        self.show_notice("")
        self.spoken = spoken
        self.ask.clear()
        self.input.clear()
        self.attached.clear()
        self.show_attached()
        self.add_message("user", text, files=files)
        self.draft, self.draft_tools = self.add_message("assistant", ""), {}
        self.draft.set_text("Thinking", finished=False)
        self.draft_text = ""
        self.submit.setText("Stop")
        self.send(
            {
                "type": "chat",
                "text": text,
                "conversation_id": self.conversation,
                "attachments": [f["id"] for f in files],
            }
        )

    def chat_event(self, kind: str, event: dict):
        if kind == "chat.started":
            self.conversation = event["conversation_id"]
        elif kind == "chat.delta":
            self.draft_text += event["text"]
            self.draft.set_text(self.draft_text, finished=False)
        elif kind == "chat.waiting" and not self.draft_text:
            text = f"The AI service is busy. Continuing in about {event['seconds']} seconds"
            self.draft.set_text(text, finished=False)
        elif kind == "chat.tool":
            self.draft_tools[event["tool"]["id"]] = event["tool"]
            self.fill_tools(self.draft, self.draft_tools.values())
        elif kind == "chat.done":
            message = event["message"]
            self.draft_text = message["content"]
            self.fill_tools(self.draft, message["tools"])
            self.finish_draft()
            if self.spoken or self.me.get("assistant", {}).get("speak_replies"):
                self.say_aloud(message["content"])
        elif kind == "chat.stopped":
            self.finish_draft()
        elif kind == "chat.error":
            self.finish_draft()
            self.show_notice(event["detail"])

    def finish_draft(self):
        self.draft.set_text(self.draft_text)
        self.draft = None
        self.submit.setText("Send")

    # --- Voice -----------------------------------------------------------------------------------

    def set_voice_state(self, state: str):
        self.dial.set_state(state)
        self.talk.setText(Dial.WORDS[state])
        self.talk.setEnabled(state != "working")

    def toggle_talk(self):
        if self.dial.state == "listening":
            self.finish_talking()
        elif self.dial.state == "speaking":
            self.silence()
        elif self.dial.state == "idle":
            self.start_talking()

    def start_talking(self, stop_on_pause=False):
        if self.recorder or self.draft:
            return
        self.stop_wake()  # two readers on one microphone fail on some drivers
        try:
            self.recorder = Recorder(
                self.config.microphone, self.level.emit, self.pause.emit, stop_on_pause
            )
        except VoiceError as exc:
            self.show_notice(str(exc))
            return self.resume_wake()
        self.set_voice_state("listening")

    def finish_talking(self):
        if not self.recorder:
            return
        recorder, self.recorder = self.recorder, None
        self.set_voice_state("working")
        language = self.me.get("assistant", {}).get("language", "en-US")

        def transcribe():
            clip = recorder.stop()
            files = {"file": ("speech.wav", clip, "audio/wav")}
            return self.api.call(
                "POST", "/api/voice/transcribe", files=files, data={"language": language}
            )["text"]

        def heard(text):
            self.set_voice_state("idle")
            self.resume_wake()
            if text:
                self.say(text, spoken=True, new=self.pages.currentIndex() != 1)
            else:
                self.show_notice("Nothing was heard. Try again.")

        def failed(error):
            self.set_voice_state("idle")
            self.resume_wake()
            self.show_error(error)

        self.jobs.run(transcribe, heard, failed)

    def say_aloud(self, markdown: str):
        from PySide6.QtCore import QLocale
        from PySide6.QtTextToSpeech import QTextToSpeech

        if self.speech is None:
            self.speech = QTextToSpeech(self)
            self.speech.stateChanged.connect(self._speech_state)
        if self.speech.state() == QTextToSpeech.State.Error:
            return self.show_notice("Windows has no voice installed for reading aloud.")
        a = self.me.get("assistant", {})
        self.speech.setLocale(QLocale(a.get("language", "en-US").replace("-", "_")))
        self.speech.setRate(max(-1.0, min(1.0, (a.get("speech_rate", 100) - 100) / 100)))
        self.speech.say(speakable(markdown))

    def _speech_state(self, state):
        speaking = state.name == "Speaking"
        if self.dial.state in ("idle", "speaking"):
            self.set_voice_state("speaking" if speaking else "idle")

    def silence(self):
        if self.speech:
            self.speech.stop()

    def interrupt(self):
        self.silence()
        if self.recorder:
            self.recorder.stream.close()
            self.recorder = None
            self.set_voice_state("idle")
            self.resume_wake()
        if self.draft:
            self.send({"type": "chat.cancel"})

    def set_wake(self, on: bool):
        self.save("/api/me/assistant", {"wake_enabled": on})

    def start_wake(self):
        if getattr(self, "wake_loading", False):
            return
        self.wake_loading = True

        def ready(listener):
            self.wake_loading = False
            if self.quitting or self.recorder:
                listener.stop()
            else:
                self.wake = listener

        def failed(error):
            self.wake_loading = False
            self.show_error(error)

        model = getattr(self, "wake_model", None)

        def load():
            listener = WakeListener(self.woke.emit, self.config.microphone, model=model)
            self.wake_model = listener.model
            return listener

        self.jobs.run(load, ready, failed)

    def resume_wake(self):
        if self.me.get("assistant", {}).get("wake_enabled") and WakeListener.installed():
            self.start_wake()

    def stop_wake(self):
        if self.wake:
            self.wake.stop()
            self.wake = None

    def wake_heard(self):
        if self.dial.state == "speaking":
            self.silence()
        self.start_talking(stop_on_pause=True)

    # --- This computer ---------------------------------------------------------------------------

    def change(self, store, key, value):
        store[key] = value
        self.config.save()
        self.reconnect()

    def fill_lists(self):
        self.apps.clear()
        for name, path in self.config.apps.items():
            item = QListWidgetItem(f"{name}  ({path})")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.apps.addItem(item)
        self.folders.clear()
        for path in self.config.folders:
            item = QListWidgetItem(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.folders.addItem(item)

    def add_app(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose an application", "", "Applications (*.exe *.lnk);;All files (*)"
        )
        if not path:
            return
        suggestion = path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        name, ok = QInputDialog.getText(
            self, "Application name", "What do you call it?", text=suggestion
        )
        if ok and name.strip():
            self.change(self.config.apps, name.strip(), path)
            self.fill_lists()

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder")
        if path and path not in self.config.folders:
            self.config.folders.append(path)
            self.config.save()
            self.fill_lists()
            self.reconnect()

    def remove_selected(self, widget: QListWidget):
        for item in widget.selectedItems():
            key = item.data(Qt.ItemDataRole.UserRole)
            if widget is self.apps:
                self.config.apps.pop(key, None)
            else:
                self.config.folders.remove(key)
        self.config.save()
        self.fill_lists()
        self.reconnect()

    def refresh_history(self):
        clear(self.actions)
        entries = self.agent.history()[:30]
        for e in entries:
            outcome = "Done" if e["ok"] else e["problem"]
            detail = f": {e['detail']}" if e["detail"] else ""
            self.actions.addWidget(
                label(
                    f"{show_time(e['at'])}   {e['action']}{detail}\n{outcome}",
                    "" if e["ok"] else "soft",
                )
            )
        if not entries:
            self.actions.addWidget(
                label("The assistant has not done anything on this computer.", "soft")
            )

    def sign_out(self):
        self.jobs.run(self.api.logout, lambda _: self.signed_out.emit())
