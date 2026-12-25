"""Entry point for 智伴控制中心 (pythonw.exe, no console window)."""

from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import ICON_FILE, LOCK_FILE, LOGS_DIR, ensure_runtime_dirs  # noqa: E402
from ui.main_window import AppContext, MainWindow  # noqa: E402


def _excepthook(exc_type, exc, tb) -> None:
    ensure_runtime_dirs()
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    with (LOGS_DIR / "gui.log").open("a", encoding="utf-8") as fh:
        fh.write(f"[{datetime.now().isoformat(timespec='seconds')}] {text}\n")
    sys.__excepthook__(exc_type, exc, tb)


def configure_qt_app() -> QtWidgets.QApplication:
    """Apply DPI PassThrough, YaHei UI font and isolated WebEngine identity."""
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps, True)
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts, True)
    QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("ZhibanCenter")
    app.setOrganizationName("Zhiban")
    font = QtGui.QFont("Microsoft YaHei UI", 10)
    font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "Segoe UI"])
    font.setStyleStrategy(QtGui.QFont.PreferAntialias)
    app.setFont(font)
    app.setFont(font, "QLabel")
    app.setFont(font, "QPushButton")
    return app


def main() -> int:
    ensure_runtime_dirs()
    sys.excepthook = _excepthook
    app = configure_qt_app()

    lock = QtCore.QLockFile(str(LOCK_FILE))
    lock.setStaleLockTime(0)
    if not lock.tryLock():
        QtWidgets.QMessageBox.information(
            None, "智伴控制中心",
            "控制中心已在运行，请勿重复启动。",
        )
        return 0

    ctx = AppContext()
    win = MainWindow(ctx)
    if ICON_FILE.is_file():
        win.setWindowIcon(QtGui.QIcon(str(ICON_FILE)))
    win.show()
    win.raise_()
    try:
        return app.exec_()
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
