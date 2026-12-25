"""Main application frame, shared context, and background read-only pollers."""

from __future__ import annotations

import threading
import time
from typing import Any

from PyQt5 import QtCore, QtGui, QtWidgets

from core import local_services as ls
from core.audio_player import AudioPlayer
from core.config import (
    ADB_SERIAL,
    ICON_FILE,
    WORKSPACE,
    ensure_runtime_dirs,
    redact,
)
from core.mic_manager import MicManager, MicState
from core.xwebd_client import XwebdClient
from .theme import QSS, pill, restyle, svg_icon


class AppSignals(QtCore.QObject):
    local_updated = QtCore.pyqtSignal(dict)
    device_updated = QtCore.pyqtSignal(dict)
    static_updated = QtCore.pyqtSignal(dict)
    mic_state = QtCore.pyqtSignal(object)
    mic_log = QtCore.pyqtSignal(str)
    message = QtCore.pyqtSignal(str)


class AppContext:
    """Shared service clients, latest snapshots and Qt signals."""

    def __init__(self) -> None:
        ensure_runtime_dirs()
        self.signals = AppSignals()
        self.xwebd = XwebdClient()
        self.mic = MicManager(on_state=self._on_mic_state, on_log=self._on_mic_log)
        self.player = AudioPlayer()
        self.local: dict[str, Any] = {}
        self.device: dict[str, Any] = {}
        self.static: dict[str, Any] = {}
        try:
            self.sound_devices: list[dict[str, Any]] = ls.list_sound_devices()
        except Exception:
            self.sound_devices = []
        self.mic_state = MicState()
        self._refresh_static()

    def _on_mic_state(self, state: MicState) -> None:
        self.mic_state = state
        self.signals.mic_state.emit(state)

    def _on_mic_log(self, line: str) -> None:
        self.signals.mic_log.emit(line)

    def _refresh_static(self) -> None:
        """Low-frequency read-only device checks (startup + manual refresh only)."""
        checks = {
            "boot_crash_count": "cat /var/upgrade/.boot_crash_count",
            "boot_markers": "ls -l /var/upgrade/.boot_happened /var/upgrade/.boot_alive_marker /var/upgrade/.boot_crash_count",
            "sair_state_file": "cat /tmp/sair_state.json",
            "wrapper_files": "ls /var/upgrade/DISABLE_SAIR_PATCH /var/upgrade/sair_wrapper.log /var/upgrade/sair_new /var/upgrade/sair_backup /var/upgrade/.boot_recovery_log /var/upgrade/.watchdog_triggered",
            "agent_conf": "cat /var/upgrade/sair_agent.conf",
            "agent_log_tail": "tail -n 3 /var/upgrade/sair_agent.log",
            "dsh_disp_log": "tail -n 8 /tmp/dsh_disp.log",
        }
        out: dict[str, Any] = {}
        for key, cmd in checks.items():
            try:
                out[key] = self.xwebd.run_static_readonly(cmd, timeout=4.0)
            except Exception as exc:
                out[key] = f"(unavailable: {type(exc).__name__})"
        self.static = out

    def refresh_static_async(self) -> None:
        QtCore.QThreadPool.globalInstance().start(_StaticRunnable(self))


class _StaticRunnable(QtCore.QRunnable):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx

    def run(self) -> None:
        try:
            self.ctx._refresh_static()
            self.ctx.signals.static_updated.emit(self.ctx.static)
        except Exception:
            pass


class _RefreshSignals(QtCore.QObject):
    done = QtCore.pyqtSignal(dict, dict)


class _RefreshRunnable(QtCore.QRunnable):
    """Serial background refresh (shares XwebdClient lock with PollerThread)."""

    def __init__(self, poller: "PollerThread") -> None:
        super().__init__()
        self.poller = poller
        self.signals = _RefreshSignals()

    def run(self) -> None:
        local_data = self.poller._collect_local()
        dev_data = self.poller._collect_device()
        self.signals.done.emit(local_data, dev_data)


class PollerThread(QtCore.QThread):
    """Single serial poller; never allows concurrent adb shell calls."""

    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._stop = threading.Event()
        self.hidden = False

    def stop(self) -> None:
        self._stop.set()
        self.wait(3000)

    def run(self) -> None:
        next_local = 0.0
        next_device = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_local:
                try:
                    data = self._collect_local()
                    self.ctx.local.update(data)
                    self.ctx.signals.local_updated.emit(data)
                except Exception:
                    pass
                next_local = now + (15.0 if self.hidden else 3.0)
            if now >= next_device:
                try:
                    data = self._collect_device()
                    self.ctx.device.update(data)
                    self.ctx.signals.device_updated.emit(data)
                except Exception:
                    pass
                interval = 10.0 if self.ctx.mic.state.running else 5.0
                next_device = now + interval
            self._stop.wait(0.5)

    def _collect_local(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ts": time.time()}
        for key, fn in (
            ("music_status", ls.get_music_status),
            ("music_live", ls.get_music_live_status),
            ("frame_healthz", ls.get_frame_healthz),
            ("frame_state", ls.get_frame_state),
            ("bridge_state", ls.get_dsh_bridge_state),
        ):
            try:
                out[key] = fn()
            except Exception as exc:
                out[key] = {"error": type(exc).__name__}
        wifi_ip = (self.ctx.device.get("system") or {}).get("wifi_ip", "")
        out["local_ips"] = ls.list_local_ips()
        try:
            out["detected_local_ip"] = ls.detect_local_ip_for(wifi_ip) if wifi_ip else ""
        except Exception:
            out["detected_local_ip"] = ""
        out["mismatch"] = ls.detect_network_mismatch(
            out.get("music_status") if isinstance(out.get("music_status"), dict) else None,
            wifi_ip,
            out["detected_local_ip"] or None,
        )
        return out

    def _collect_device(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ts": time.time(), "serial": ADB_SERIAL}
        for key, path in (
            ("ping", "/api/ping"),
            ("system", "/api/system"),
            ("services", "/api/services"),
            ("assistant", "/api/assistant/status"),
            ("version", "/api/version"),
        ):
            try:
                out[key] = self.ctx.xwebd.get(path, timeout=4.0)
            except Exception as exc:
                out[key] = {"error": redact(str(exc))}
        return out


class MainWindow(QtWidgets.QMainWindow):
    PAGES = [
        ("设备总览", "dashboard", "dashboard"),
        ("录音与虚拟麦", "mic", "mic"),
        ("音乐台", "music", "music"),
        ("AI 副屏", "screen", "screen"),
        ("设备工具", "tools", "tools"),
        ("快捷入口", "links", "links"),
    ]

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("智伴控制中心 · GS705B")
        self.resize(1240, 800)
        self.setMinimumSize(1024, 680)
        if ICON_FILE.is_file():
            self.setWindowIcon(QtGui.QIcon(str(ICON_FILE)))
        self.setStyleSheet(QSS)
        self._build_ui()
        self.poller = PollerThread(ctx, self)
        self.poller.start()
        ctx.signals.message.connect(self._show_message)
        ctx.refresh_static_async()
        QtCore.QTimer.singleShot(200, self._initial_refresh)

    def _initial_refresh(self) -> None:
        self._start_refresh(announce=False)

    def _start_refresh(self, announce: bool = True) -> None:
        self.refresh_btn.setEnabled(False)
        worker = _RefreshRunnable(self.poller)
        self._refresh_worker = worker

        def on_done(local_data: dict[str, Any], dev_data: dict[str, Any]) -> None:
            self.ctx.local.update(local_data)
            self.ctx.signals.local_updated.emit(local_data)
            self.ctx.device.update(dev_data)
            self.ctx.signals.device_updated.emit(dev_data)
            self.refresh_btn.setEnabled(True)
            if announce:
                self._show_message("已刷新设备与本地服务状态")

        worker.signals.done.connect(on_done)
        QtCore.QThreadPool.globalInstance().start(worker)

    def _build_ui(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = QtWidgets.QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.statusBar().setSizeGripEnabled(False)

        # Sidebar
        sidebar = QtWidgets.QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(200)
        side_lay = QtWidgets.QVBoxLayout(sidebar)
        side_lay.setContentsMargins(0, 0, 0, 10)
        brand_row = QtWidgets.QHBoxLayout()
        brand_row.setContentsMargins(14, 14, 6, 0)
        if ICON_FILE.is_file():
            logo = QtWidgets.QLabel()
            logo.setPixmap(QtGui.QPixmap(str(ICON_FILE)).scaled(28, 28, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
            brand_row.addWidget(logo)
        brand = QtWidgets.QLabel("智伴控制中心")
        brand.setObjectName("brand")
        brand_row.addWidget(brand, 1)
        side_lay.addLayout(brand_row)
        sub = QtWidgets.QLabel(f"GS705B · {ADB_SERIAL[:8] if ADB_SERIAL else 'auto'}")
        sub.setObjectName("subbrand")
        side_lay.addWidget(sub)
        self.nav_buttons: dict[str, QtWidgets.QPushButton] = {}
        self.nav_group = QtWidgets.QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for title, key, icon_name in self.PAGES:
            btn = QtWidgets.QPushButton(f"  {title}")
            btn.setProperty("nav", True)
            btn.setCheckable(True)
            btn.setIcon(svg_icon(icon_name, "#64748B", 18))
            btn.setIconSize(QtCore.QSize(18, 18))
            side_lay.addWidget(btn)
            self.nav_group.addButton(btn)
            self.nav_buttons[key] = btn
        side_lay.addStretch(1)
        foot = QtWidgets.QLabel("v1.0 · 安全只读优先")
        foot.setObjectName("hint")
        foot.setAlignment(QtCore.Qt.AlignCenter)
        side_lay.addWidget(foot)
        layout.addWidget(sidebar)

        # Right column
        right = QtWidgets.QWidget()
        right_lay = QtWidgets.QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        topbar = QtWidgets.QFrame()
        topbar.setObjectName("topbar")
        top_lay = QtWidgets.QHBoxLayout(topbar)
        top_lay.setContentsMargins(18, 10, 18, 10)
        top_lay.setSpacing(8)
        self.pills: dict[str, QtWidgets.QLabel] = {}
        for key, label in (
            ("adb", "● ADB --"), ("xwebd", "● xwebd --"), ("sair", "● sair --"),
            ("music", "● 音乐台 --"), ("frame", "● 副屏 --"), ("mic", "● 虚拟麦 --"),
        ):
            p = pill(label)
            self.pills[key] = p
            top_lay.addWidget(p)
        top_lay.addStretch(1)
        self.refresh_btn = QtWidgets.QPushButton("全局刷新")
        self.refresh_btn.setIcon(svg_icon("refresh", "#FFFFFF", 16))
        self.refresh_btn.setIconSize(QtCore.QSize(16, 16))
        self.refresh_btn.setProperty("primary", True)
        self.refresh_btn.clicked.connect(lambda: self._start_refresh(announce=True))
        top_lay.addWidget(self.refresh_btn)
        right_lay.addWidget(topbar)

        self.stack = QtWidgets.QStackedWidget()
        self.pages: dict[str, QtWidgets.QWidget] = {}
        from .page_dashboard import DashboardPage
        from .page_mic import MicPage
        from .page_music import MusicPage
        from .page_screen import ScreenPage
        from .page_tools import ToolsPage
        from .page_links import LinksPage

        page_classes = {
            "dashboard": DashboardPage, "mic": MicPage, "music": MusicPage,
            "screen": ScreenPage, "tools": ToolsPage, "links": LinksPage,
        }
        for key, cls in page_classes.items():
            page = cls(self.ctx)
            self.pages[key] = page
            self.stack.addWidget(page)

        for key, btn in self.nav_buttons.items():
            btn.clicked.connect(lambda _checked=False, k=key: self.switch_page(k))
        self.nav_buttons["dashboard"].setChecked(True)
        self.stack.setCurrentWidget(self.pages["dashboard"])
        right_lay.addWidget(self.stack)
        layout.addWidget(right)

        ctx = self.ctx
        ctx.signals.device_updated.connect(self._update_device_pills)
        ctx.signals.local_updated.connect(self._update_local_pills)
        ctx.signals.mic_state.connect(self._update_mic_pill)

    def switch_page(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        self.nav_buttons[key].setChecked(True)
        for name, page in self.pages.items():
            if hasattr(page, "set_visible_page"):
                page.set_visible_page(name == key)

    def _set_pill(self, key: str, text: str, level: str) -> None:
        p = self.pills[key]
        p.setObjectName({"ok": "pill_ok", "warn": "pill_warn", "bad": "pill_bad", "info": "pill_info"}.get(level, "pill"))
        p.setText(text)
        restyle(p)

    def _update_device_pills(self, data: dict[str, Any]) -> None:
        ping_ok = isinstance(data.get("ping"), dict) and data["ping"].get("ok") is True
        self._set_pill("adb", "● ADB 在线" if ping_ok else "● ADB 离线", "ok" if ping_ok else "bad")
        ver = (data.get("version") or {}).get("version", "")
        self._set_pill("xwebd", f"● xwebd {ver}" if ver else "● xwebd 离线", "ok" if ver else "bad")
        assistant = data.get("assistant") or {}
        state = assistant.get("state") if isinstance(assistant, dict) else None
        self._set_pill("sair", f"● sair {state}" if state else "● sair 离线",
                       "ok" if state == "Idle" else ("warn" if state else "bad"))

    def _update_local_pills(self, data: dict[str, Any]) -> None:
        status = data.get("music_status") or {}
        agent = status.get("agent") or {} if isinstance(status, dict) else {}
        online = bool(agent.get("online"))
        music_ok = bool(status.get("ok"))
        self._set_pill("music", "● 音乐台 Agent在线" if online else ("● 音乐台 在线" if music_ok else "● 音乐台 离线"),
                       "ok" if online or music_ok else "bad")
        self._set_pill("frame", "● 副屏 心跳正常" if (data.get("frame_state") or {}).get("meta")
                       else "● 副屏 离线", "ok" if (data.get("frame_state") or {}).get("meta") else "bad")

    def _update_mic_pill(self, state: MicState) -> None:
        if state.running:
            if state.mock:
                self._set_pill("mic", "● 虚拟麦 模拟中", "info")
            else:
                self._set_pill("mic", "● 虚拟麦 推流中" if state.virtual_mic else "● 推流 仅录音", "ok")
        else:
            self._set_pill("mic", "● 虚拟麦 已停止", "neutral")

    def _show_message(self, text: str) -> None:
        self.statusBar().showMessage(redact(str(text)), 6000)

    def changeEvent(self, event) -> None:
        if event.type() == QtCore.QEvent.WindowStateChange:
            self.poller.hidden = self.isMinimized() or self.isHidden()
        super().changeEvent(event)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self.ctx.mic.state.running:
            reply = QtWidgets.QMessageBox.question(
                self, "退出确认",
                "当前正在使用机器人麦克风，退出时停止推流并恢复唤醒词吗？",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No | QtWidgets.QMessageBox.Cancel,
                QtWidgets.QMessageBox.Yes,
            )
            if reply == QtWidgets.QMessageBox.Cancel:
                event.ignore()
                return
            if reply == QtWidgets.QMessageBox.Yes:
                self.ctx.mic.stop()
        for page in self.pages.values():
            if hasattr(page, "shutdown"):
                try:
                    page.shutdown()
                except Exception:
                    pass
        self.poller.stop()
        event.accept()
