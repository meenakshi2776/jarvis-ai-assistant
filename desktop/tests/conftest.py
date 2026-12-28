import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from jarvis_desktop.config import Config


class MemoryStore:
    def __init__(self, token=None):
        self.token = token

    def read(self):
        return self.token

    def write(self, token):
        self.token = token


@pytest.fixture
def store():
    return MemoryStore()


@pytest.fixture
def config(tmp_path):
    return Config(tmp_path / "settings.json")


@pytest.fixture(scope="session")
def qt():
    from PySide6.QtWidgets import QApplication

    from jarvis_desktop.widgets import STYLE

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    return app
