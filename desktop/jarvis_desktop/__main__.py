import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox

from .api import Api
from .config import Config, valid_server
from .widgets import STYLE
from .window import Jobs, LoginDialog, Window


class App:
    def __init__(self, qt: QApplication):
        self.qt = qt
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        self.icon = QIcon(str(root / "assets" / "icon.png"))
        qt.setWindowIcon(self.icon)
        self.config = Config()
        self.window: Window | None = None

    def choose_server(self) -> bool:
        while not valid_server(self.config.server):
            text = "Address of your JARVIS AI server, starting with https://"
            url, ok = QInputDialog.getText(None, "JARVIS AI", text, text=self.config.server)
            if not ok:
                return False
            self.config.server = url.strip().rstrip("/")
        self.config.save()
        return True

    def open(self):
        if self.window:
            self.window.shut_down()
            self.window.tray.hide()
            self.window.deleteLater()
            self.window = None
        api = Api(self.config.server)
        if not api.refresh_token:
            jobs = Jobs(lambda e: QMessageBox.warning(None, "JARVIS AI", str(e)))
            if LoginDialog(api, jobs).exec() != QDialog.DialogCode.Accepted:
                return self.qt.quit()
        self.window = Window(self.config, api, self.icon)
        self.window.signed_out.connect(lambda: QTimer.singleShot(0, self.open))
        self.window.show()
        self.window.start()


def main() -> int:
    qt = QApplication(sys.argv)
    qt.setApplicationName("JARVIS AI")
    qt.setQuitOnLastWindowClosed(False)
    qt.setStyleSheet(STYLE)

    # A second start brings the running window forward.
    probe = QLocalSocket()
    probe.connectToServer("jarvis-ai-desktop")
    if probe.waitForConnected(300):
        return 0
    QLocalServer.removeServer("jarvis-ai-desktop")
    server = QLocalServer()
    server.listen("jarvis-ai-desktop")

    app = App(qt)
    server.newConnection.connect(lambda: app.window and app.window.bring_up())
    if not app.choose_server():
        return 0
    QTimer.singleShot(0, app.open)
    if "--self-test" in sys.argv:  # used by the build to prove that the packaged program starts
        QTimer.singleShot(4000, qt.quit)
    return qt.exec()


if __name__ == "__main__":
    sys.exit(main())
