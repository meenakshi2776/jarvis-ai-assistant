import math
import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

GROUND, PANEL, RAISED, LINE = "#0d2329", "#143139", "#1d404a", "#2c525d"
INK, SOFT, SIGNAL, ACCENT = "#eaf1ed", "#a3babc", "#f4b63f", "#f7c766"
DANGER, GOOD, ON_SIGNAL = "#ff9580", "#86d6b4", "#1b1403"

STYLE = f"""
* {{ font-family: 'Segoe UI', sans-serif; font-size: 15px; color: {INK}; }}
QMainWindow, QDialog, QStackedWidget, QScrollArea, #page {{ background: {GROUND}; border: 0; }}
QMessageBox {{ background: {PANEL}; }}
QLabel {{ background: transparent; }}
#title {{ font-size: 26px; font-weight: 600; }}
#heading {{ font-size: 18px; font-weight: 600; }}
#soft {{ color: {SOFT}; }}
#error {{ color: {DANGER}; }}
#side {{ background: {GROUND}; border-right: 1px solid {LINE}; }}
#card {{ border: 1px solid {LINE}; border-radius: 8px; }}
#waiting {{ border: 1px solid {SIGNAL}; border-radius: 8px; }}
#mine {{ background: {RAISED}; border-radius: 12px; }}
QLineEdit, QPlainTextEdit, QComboBox, QDateTimeEdit, QListWidget {{
  background: {PANEL}; border: 1px solid {LINE}; border-radius: 6px; padding: 8px;
  selection-background-color: {SIGNAL}; selection-color: {ON_SIGNAL}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QListWidget:focus {{ border-color: {SIGNAL}; }}
QComboBox QAbstractItemView {{ background: {PANEL}; selection-background-color: {RAISED}; }}
QPushButton {{ background: transparent; border: 1px solid {LINE}; border-radius: 6px; padding: 9px 16px; font-weight: 600; }}
QPushButton:hover {{ background: {RAISED}; }}
QPushButton:focus {{ border-color: {SIGNAL}; }}
QPushButton:disabled {{ color: {SOFT}; }}
QPushButton#main {{ background: {SIGNAL}; color: {ON_SIGNAL}; border-color: {SIGNAL}; }}
QPushButton#main:disabled {{ background: {LINE}; border-color: {LINE}; }}
QPushButton#nav {{ text-align: left; border: 0; font-weight: 400; color: {SOFT}; padding: 12px; }}
QPushButton#nav:checked {{ background: {RAISED}; color: {INK}; font-weight: 600; }}
QPushButton#quiet {{ border: 0; color: {SOFT}; font-weight: 400; padding: 6px 8px; }}
QCheckBox {{ spacing: 10px; padding: 6px 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""  # noqa: E501


def label(text="", name="", wrap=True) -> QLabel:
    out = QLabel(text)
    out.setObjectName(name)
    out.setWordWrap(wrap)
    out.setTextFormat(Qt.TextFormat.PlainText)
    return out


def button(text, slot=None, name="") -> QPushButton:
    out = QPushButton(text)
    out.setObjectName(name)
    out.setCursor(Qt.CursorShape.PointingHandCursor)
    if slot:
        out.clicked.connect(lambda: slot())
    return out


def clear(layout) -> None:
    while item := layout.takeAt(0):
        if widget := item.widget():
            widget.setParent(None)
            widget.deleteLater()


class Dial(QAbstractButton):
    """The day as a ring with the talk button in the middle. The ring follows the voice."""

    TICKS = 96
    WORDS = {"idle": "Talk", "listening": "Finish", "working": "Reading", "speaking": "Stop"}

    def __init__(self):
        super().__init__()
        self.state, self.marks = "idle", []
        self.levels = [0.0] * (self.TICKS // 2 + 1)
        self.setAccessibleName("Talk")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.timer = QTimer(self, interval=30000)
        self.timer.timeout.connect(self.update)
        self.timer.start()

    def sizeHint(self):
        return QSize(300, 300)

    def set_state(self, state: str) -> None:
        self.state = state
        self.levels = [0.0] * len(self.levels)
        self.setAccessibleName(self.WORDS[state])
        self.setEnabled(state != "working")
        self.update()

    def set_level(self, level: float) -> None:
        self.levels = [level, level, *self.levels[:-2]]
        self.update()

    def hitButton(self, pos) -> bool:
        centre = self.rect().center()
        side = min(self.width(), self.height())
        return math.hypot(pos.x() - centre.x(), pos.y() - centre.y()) <= side * 0.27

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        p.translate(self.width() / 2, self.height() / 2)
        p.scale(side / 320, side / 320)
        now = QTime.currentTime().msecsSinceStartOfDay() / 86400000

        def line(fraction, outer, inner, color, width):
            angle = fraction * math.tau - math.pi / 2
            x, y = math.cos(angle), math.sin(angle)
            p.setPen(QPen(QColor(color), width, c=Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x * outer, y * outer), QPointF(x * inner, y * inner))

        listening = self.state == "listening"
        for i in range(self.TICKS):
            hour = i % 4 == 0
            inner = 122 if i % 24 == 0 else 128 if hour else 135
            if listening:
                inner = 134 - self.levels[min(i, self.TICKS - i)] * 34
            passed = SOFT if i / self.TICKS <= now else LINE
            line(i / self.TICKS, 142, inner, SIGNAL if listening else passed, 2.4 if hour else 1.6)
        if not listening:
            line(now, 142, 112, SIGNAL, 4)
        for fraction, kind in self.marks:
            angle = fraction * math.tau - math.pi / 2
            p.setPen(QPen(QColor(SIGNAL), 2.5))
            p.setBrush(QColor(SIGNAL if kind == "reminder" else GROUND))
            p.drawEllipse(QPointF(math.cos(angle) * 152, math.sin(angle) * 152), 5, 5)
        p.setPen(QPen(QColor(INK), 3) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor(SIGNAL).darker(108 if self.isDown() else 100))
        p.drawEllipse(QPointF(0, 0), 84, 84)
        font = QFont(self.font())
        font.setPixelSize(23)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(ON_SIGNAL))
        p.drawText(QRectF(-84, -84, 168, 168), Qt.AlignmentFlag.AlignCenter, self.WORDS[self.state])
        p.end()


class ToolCard(QFrame):
    decided = Signal(str, bool)
    WORDS = {
        "running": "Working",
        "succeeded": "Done",
        "failed": "Failed",
        "needs_confirmation": "Needs your approval",
        "declined": "Declined",
    }

    def __init__(self, tool: dict):
        super().__init__()
        waiting = tool["status"] == "needs_confirmation"
        self.setObjectName("waiting" if waiting else "card")
        box = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(label(tool["label"]), 1)
        name = "error" if tool["status"] == "failed" else "soft"
        top.addWidget(label(self.WORDS[tool["status"]], name, wrap=False))
        box.addLayout(top)
        if tool["status"] == "failed":
            box.addWidget(label(tool["result"], "error"))
        if waiting:
            for key, value in tool["arguments"].items():
                if value not in ("", None) and key != "id":
                    box.addWidget(label(f"{key.replace('_', ' ')}: {value}", "soft"))
            row = QHBoxLayout()
            row.addWidget(button("Approve", lambda: self.decided.emit(tool["id"], True), "main"))
            row.addWidget(button("Decline", lambda: self.decided.emit(tool["id"], False)))
            row.addStretch()
            box.addLayout(row)


class Message(QWidget):
    speak = Signal(str)

    def __init__(self, role: str, text: str, copy=None):
        super().__init__()
        self.role, self.text = role, ""
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.tools = QVBoxLayout()
        box.addLayout(self.tools)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            self.body.setObjectName("mine")
            self.body.setMargin(12)
            self.body.setTextFormat(Qt.TextFormat.PlainText)
            line = QHBoxLayout()
            line.addStretch(1)
            line.addWidget(self.body, 4)
            box.addLayout(line)
        else:
            self.body.setTextFormat(Qt.TextFormat.MarkdownText)
            box.addWidget(self.body)
            row.addWidget(button("Copy", lambda: copy(self.text) if copy else None, "quiet"))
            row.addWidget(button("Read aloud", lambda: self.speak.emit(self.text), "quiet"))
            row.addStretch()
            box.addWidget(self.actions)
        self.actions.setVisible(False)
        self.set_text(text)

    def add_photo(self, pixmap, name: str) -> None:
        photo = QLabel()
        photo.setAccessibleName(name)
        keep, smooth = (
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        photo.setPixmap(pixmap.scaled(320, 240, keep, smooth))
        photo.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.tools.addWidget(photo)

    def add_file(self, name: str) -> None:
        line = label(name, "soft")
        line.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.tools.addWidget(line)

    def set_text(self, text: str, finished=True) -> None:
        self.text = text
        # Images in an answer could report back to whoever wrote it, so only their text is shown.
        shown = text if self.role == "user" else re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
        self.body.setText(shown)
        self.body.setVisible(bool(text))
        self.actions.setVisible(self.role == "assistant" and finished and bool(text))
