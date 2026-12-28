# Build on Windows: pyinstaller jarvis.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

datas = [("assets/icon.png", "assets")]
if Path("server.txt").is_file():
    datas.append(("server.txt", "."))
binaries, hidden = [], ["keyring.backends.Windows"]
try:
    for package in ("openwakeword", "onnxruntime"):
        d, b, h = collect_all(package)
        datas, binaries, hidden = datas + d, binaries + b, hidden + h
except Exception:
    pass  # the wake phrase is optional

a = Analysis(["run.py"], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="JARVIS AI", icon="assets/icon.ico", console=False)
COLLECT(exe, a.binaries, a.datas, name="JARVIS AI")
