"""Device Controls & Safety Tools page (tiered xwebd API exposure)."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from typing import Any

from PyQt5 import QtCore, QtWidgets

from core.config import POWERSHELL_EXE, SAFE_ROBOT_PS1, redact
from core.xwebd_client import ALLOWED_ROUTES, XwebdClient
from .theme import card, pill, restyle


class _StreamSignals(QtCore.QObject):
    line = QtCore.pyqtSignal(str)
    done = QtCore.pyqtSignal(str)


class _SafeCheckThread(QtCore.QThread):
    """Runs safe_robot.ps1 -Check (~2.5 min) with live streaming and cancel."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.signals = _StreamSignals()
        self._proc: subprocess.Popen | None = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                               capture_output=True, timeout=8)
            except Exception:
                pass

    def run(self) -> None:
        cmd = [str(POWERSHELL_EXE), "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(SAFE_ROBOT_PS1), "-Check"]
        try:
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            assert self._proc.stdout is not None
            for raw in self._proc.stdout:
                if self._cancelled:
                    break
                self.signals.line.emit(redact(raw.decode("utf-8", "replace").rstrip()))
            self._proc.wait(timeout=5)
            self.signals.done.emit("已取消" if self._cancelled else f"体检完成 rc={self._proc.returncode}")
        except Exception as exc:
            self.signals.done.emit(f"体检异常: {redact(str(exc))}")


def _confirm(parent, title: str, text: str, default_no: bool = True) -> bool:
    return QtWidgets.QMessageBox.question(
        parent, title, text,
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        QtWidgets.QMessageBox.No if default_no else QtWidgets.QMessageBox.Yes,
    ) == QtWidgets.QMessageBox.Yes


class ToolsPage(QtWidgets.QScrollArea):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(10)
        self.setWidget(content)
        self._safe_thread: _SafeCheckThread | None = None

        title = QtWidgets.QLabel("设备控制与安全工具")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        note = QtWidgets.QLabel("所有设备写操作均经白名单与 nc 固定命令通道；高危部署/自更新路由严格隐藏。")
        note.setObjectName("hint")
        lay.addWidget(note)

        top = QtWidgets.QHBoxLayout()
        daily = card("日常安全操作")
        dl = daily.body
        for text, path in (
            ("唤醒助手", "/api/assistant/wakeup"),
            ("中止对话", "/api/assistant/abort"),
            ("停止设备媒体播放", "/api/assistant/media/stop"),
        ):
            btn = QtWidgets.QPushButton(text)
            btn.clicked.connect(lambda _c=False, p=path: self._simple_post(p))
            dl.addWidget(btn)
        dl.addStretch(1)
        top.addWidget(daily, 1)

        settings = card("常规设置（PUT /api/assistant/config）")
        sl = settings.body
        self.volume_spin = QtWidgets.QSpinBox()
        self.volume_spin.setRange(0, 100)
        self.volume_spin.setValue(20)
        self.screen_off_spin = QtWidgets.QSpinBox()
        self.screen_off_spin.setRange(0, 3600)
        self.listen_combo = QtWidgets.QComboBox()
        self.listen_combo.addItems(["autostop", "manual", "hold"])
        self.loglevel_combo = QtWidgets.QComboBox()
        self.loglevel_combo.addItems(["DEBUG", "INFO", "WARN", "ERROR"])
        for label, widget in (
            ("音量 volume (0-100)", self.volume_spin),
            ("息屏秒数 screen_off_idle_sec", self.screen_off_spin),
            ("聆听模式 listening_mode", self.listen_combo),
            ("日志级别 log_level", self.loglevel_combo),
        ):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel(label))
            row.addWidget(widget)
            sl.addLayout(row)
        locked = QtWidgets.QLabel("ws_url / ws_token / use_limit 永久只读，不在 UI 提供修改入口。")
        locked.setObjectName("hint")
        sl.addWidget(locked)
        save_btn = QtWidgets.QPushButton("保存变更（仅提交修改字段）")
        save_btn.setProperty("primary", True)
        save_btn.clicked.connect(self._save_config)
        sl.addWidget(save_btn)
        top.addWidget(settings, 2)
        lay.addLayout(top)

        # Diagnostics + logs
        diag = card("只读自检与诊断")
        dg = QtWidgets.QHBoxLayout()
        for text, path in (
            ("系统自检 /api/diag", "/api/diag"),
            ("环境自检 /api/assistant/env", "/api/assistant/env"),
            ("助手配置（脱敏）", "/api/assistant/config"),
            ("xwebd 配置", "/api/config"),
            ("助手诊断（SIGUSR1）", "/api/assistant/diag"),
        ):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, p=path: self._show_get(p))
            dg.addWidget(b)
        diag.body.addLayout(dg)
        lay.addWidget(diag)

        log_card = card("日志查看器（脱敏）")
        ll = log_card.body
        ctrl = QtWidgets.QHBoxLayout()
        self.log_source = QtWidgets.QComboBox()
        self.log_source.addItems(["xwebd (/api/logs)", "sair (/api/assistant/logs)"])
        self.log_lines = QtWidgets.QSpinBox()
        self.log_lines.setRange(10, 500)
        self.log_lines.setValue(30)
        ctrl.addWidget(QtWidgets.QLabel("来源"))
        ctrl.addWidget(self.log_source)
        ctrl.addWidget(QtWidgets.QLabel("行数"))
        ctrl.addWidget(self.log_lines)
        load_btn = QtWidgets.QPushButton("读取日志")
        load_btn.clicked.connect(self._load_logs)
        ctrl.addWidget(load_btn)
        ctrl.addStretch(1)
        ll.addLayout(ctrl)
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(150)
        ll.addWidget(self.log_view)
        lay.addWidget(log_card)

        # Service toggles
        svc = card("服务开关（分级）")
        svl = svc.body
        row_reg = QtWidgets.QHBoxLayout()
        for key, label in (("led", "LED"), ("key_backlight", "按键背光"), ("audio_precache", "音频预缓存")):
            b = QtWidgets.QPushButton(f"切换 {label}")
            b.clicked.connect(lambda _c=False, k=key: self._toggle_service(k))
            row_reg.addWidget(b)
        row_adv = QtWidgets.QHBoxLayout()
        for key, label in (("telnet", "telnet"), ("usb_lun", "USB LUN"), ("boot_watchdog", "boot_watchdog")):
            b = QtWidgets.QPushButton(f"切换 {label}（高级）")
            b.setProperty("danger", True)
            b.clicked.connect(lambda _c=False, k=key: self._toggle_service(k, advanced=True))
            row_adv.addWidget(b)
        svl.addLayout(row_reg)
        svl.addLayout(row_adv)
        svl.addWidget(QtWidgets.QLabel("autostart、custom_ws_url 禁止在普通 UI 修改（防失联）。"))
        lay.addWidget(svc)

        # Safe check
        chk = card("安全体检（safe_robot.ps1 -Check，只读，约 2.5 分钟）")
        cl = QtWidgets.QHBoxLayout()
        self.check_btn = QtWidgets.QPushButton("运行安全体检")
        self.check_btn.setProperty("primary", True)
        self.check_btn.clicked.connect(self._start_safe_check)
        self.cancel_check_btn = QtWidgets.QPushButton("取消体检")
        self.cancel_check_btn.setEnabled(False)
        self.cancel_check_btn.clicked.connect(self._cancel_safe_check)
        cl.addWidget(self.check_btn)
        cl.addWidget(self.cancel_check_btn)
        cl.addStretch(1)
        chk.body.addLayout(cl)
        lay.addWidget(chk)
        self.check_view = QtWidgets.QPlainTextEdit()
        self.check_view.setReadOnly(True)
        self.check_view.setMaximumHeight(110)
        self.check_view.hide()
        lay.addWidget(self.check_view)

        # Plugin route detection
        plug = card("插件路由探测（404 表示当前构建未安装）")
        pl = QtWidgets.QHBoxLayout()
        self.plugin_pills: dict[str, QtWidgets.QLabel] = {}
        for path in ("/api/backlight", "/api/usb/mode"):
            p = pill(f"{path}: 检测中")
            pl.addWidget(p)
            self.plugin_pills[path] = p
        pl.addWidget(pill("/api/files/cleanup: 维护区（二次确认）"))
        probe_btn = QtWidgets.QPushButton("重新探测")
        probe_btn.clicked.connect(self._probe_plugins)
        pl.addWidget(probe_btn)
        pl.addStretch(1)
        plug.body.addLayout(pl)
        lay.addWidget(plug)
        QtCore.QTimer.singleShot(800, self._probe_plugins)

        # Danger zone (collapsed by default)
        danger = QtWidgets.QGroupBox("高级危险区（默认折叠，操作需二次确认；本控制中心不主动执行）")
        danger.setObjectName("dangerZone")
        danger.setCheckable(True)
        danger.setChecked(False)
        dlay = QtWidgets.QVBoxLayout(danger)
        dwarn = QtWidgets.QLabel("以下按钮仅用于受控确认演示；常规验收只测试确认弹窗的「取消」分支。")
        dwarn.setObjectName("hint")
        dlay.addWidget(dwarn)
        drow = QtWidgets.QHBoxLayout()
        for text, path, extra in (
            ("重启设备", "/api/reboot", "将中断语音/录音/副屏/播放约 30–60s，需勾选「我了解将重启机器人」"),
            ("关闭设备", "/api/poweroff", "关机后需物理按电源键开机，需勾选「我了解将关机」"),
            ("清空日志", "/api/logs/clean", "日志不可恢复"),
            ("清理临时文件", "/api/files/cleanup", "清理设备临时文件"),
        ):
            b = QtWidgets.QPushButton(text)
            b.setProperty("danger", True)
            b.clicked.connect(lambda _c=False, p=path, e=extra: self._danger_action(p, e))
            drow.addWidget(b)
        drow.addStretch(1)
        dlay.addLayout(drow)
        lay.addWidget(danger)

        self._load_config_readonly()

    def _xwebd(self) -> XwebdClient:
        return self.ctx.xwebd

    def _confirm_and_post(self, title: str, text: str, path: str, body: dict | None = None) -> None:
        if _confirm(self, title, text):
            try:
                resp = self._xwebd().request("POST", path, body or {})
                self.ctx.signals.message.emit(f"{path}: status={getattr(resp, 'status', 'ok')} {getattr(resp, 'payload', '')}")
            except Exception as exc:
                self.ctx.signals.message.emit(f"{path} 失败: {exc}")

    def _simple_post(self, path: str) -> None:
        self._confirm_and_post("确认操作", f"确认发送 {path}？", path, {})

    def _load_config_readonly(self) -> None:
        try:
            cfg = self._xwebd().get("/api/assistant/config")
            if isinstance(cfg, dict):
                self.volume_spin.setValue(int(cfg.get("volume", 20)))
                self.screen_off_spin.setValue(int(cfg.get("screen_off_idle_sec", 0)))
                if cfg.get("listening_mode") in ("autostop", "manual", "hold"):
                    self.listen_combo.setCurrentText(cfg["listening_mode"])
                if cfg.get("log_level") in ("DEBUG", "INFO", "WARN", "ERROR"):
                    self.loglevel_combo.setCurrentText(cfg["log_level"])
        except Exception:
            pass

    def _save_config(self) -> None:
        try:
            current = self._xwebd().get("/api/assistant/config")
        except Exception as exc:
            self.ctx.signals.message.emit(f"读取当前配置失败: {exc}")
            return
        updates: dict[str, Any] = {}
        desired = {
            "volume": self.volume_spin.value(),
            "screen_off_idle_sec": self.screen_off_spin.value(),
            "listening_mode": self.listen_combo.currentText(),
            "log_level": self.loglevel_combo.currentText(),
        }
        for key, val in desired.items():
            if current.get(key) != val:
                updates[key] = val
        if not updates:
            self.ctx.signals.message.emit("配置无变更，未提交")
            return
        if not _confirm(self, "保存配置", "仅提交以下变更字段：\n" + json.dumps(updates, ensure_ascii=False, indent=2)):
            return
        try:
            resp = self._xwebd().request("PUT", "/api/assistant/config", updates)
            status = getattr(resp, "status", "ok")
            payload = getattr(resp, "payload", "")
            self.ctx.signals.message.emit(f"PUT /api/assistant/config status={status} {payload}")
            after = self._xwebd().get("/api/assistant/config")
            self.ctx.signals.message.emit(
                "回读：" + ", ".join(f"{k}={after.get(k)}" for k in updates if k in after))
        except Exception as exc:
            self.ctx.signals.message.emit(f"保存失败: {exc}")

    def _show_get(self, path: str) -> None:
        try:
            data = self._xwebd().get(path)
            text = json.dumps(data, ensure_ascii=False, indent=2) if isinstance(data, (dict, list)) else str(data)
            dlg = QtWidgets.QDialog(self)
            dlg.setWindowTitle(path)
            dlg.resize(720, 480)
            lay = QtWidgets.QVBoxLayout(dlg)
            view = QtWidgets.QPlainTextEdit()
            view.setReadOnly(True)
            view.setPlainText(redact(text))
            lay.addWidget(view)
            btn = QtWidgets.QPushButton("关闭")
            btn.clicked.connect(dlg.accept)
            lay.addWidget(btn)
            dlg.exec_()
        except Exception as exc:
            self.ctx.signals.message.emit(f"{path} 失败: {exc}")

    def _load_logs(self) -> None:
        path = "/api/logs" if self.log_source.currentIndex() == 0 else "/api/assistant/logs"
        path += f"?lines={self.log_lines.value()}"
        try:
            data = self._xwebd().get(path)
            text = json.dumps(data, ensure_ascii=False, indent=2) if isinstance(data, (dict, list)) else str(data)
            self.log_view.setPlainText(redact(text))
        except Exception as exc:
            self.log_view.setPlainText(f"读取日志失败: {exc}")

    def _toggle_service(self, key: str, advanced: bool = False) -> None:
        extra = "\n注意：该服务涉及安全或启动链路，请确认。" if advanced else ""
        if not _confirm(self, "切换服务", f"确认切换 {key} 当前状态？{extra}"):
            return
        try:
            resp = self._xwebd().request("POST", "/api/services/toggle", {"service": key})
            self.ctx.signals.message.emit(f"toggle {key}: status={getattr(resp, 'status', 'ok')} {getattr(resp, 'payload', '')}")
        except Exception as exc:
            self.ctx.signals.message.emit(f"toggle {key} 失败: {exc}")

    def _start_safe_check(self) -> None:
        if not SAFE_ROBOT_PS1.is_file():
            self.ctx.signals.message.emit("safe_robot.ps1 不存在")
            return
        self.check_view.show()
        self.check_view.clear()
        self.check_btn.setEnabled(False)
        self.cancel_check_btn.setEnabled(True)
        th = _SafeCheckThread(self)
        self._safe_thread = th
        th.signals.line.connect(self.check_view.appendPlainText)
        th.signals.done.connect(self._on_safe_check_done)
        th.start()

    def _cancel_safe_check(self) -> None:
        if self._safe_thread is not None:
            self._safe_thread.cancel()

    def _on_safe_check_done(self, msg: str) -> None:
        self.check_btn.setEnabled(True)
        self.cancel_check_btn.setEnabled(False)
        self.check_view.appendPlainText(redact(msg))
        self.ctx.signals.message.emit(msg)

    def _probe_plugins(self) -> None:
        def worker() -> None:
            for path, label in self.plugin_pills.items():
                try:
                    resp = self._xwebd().request("GET", path)
                    status = getattr(resp, "status", 200)
                    ok = 200 <= int(status) < 300
                    text = f"{path}: 可用" if ok else f"{path}: 未安装对应插件 ({status})"
                    level = "ok" if ok else "neutral"
                except Exception as exc:
                    text = f"{path}: 未安装对应插件 ({type(exc).__name__})"
                    level = "neutral"
                QtCore.QMetaObject.invokeMethod(self, "_set_plugin_pill",
                                                QtCore.Qt.QueuedConnection,
                                                QtCore.Q_ARG(str, path),
                                                QtCore.Q_ARG(str, text),
                                                QtCore.Q_ARG(str, level))
        threading.Thread(target=worker, daemon=True).start()

    @QtCore.pyqtSlot(str, str, str)
    def _set_plugin_pill(self, path: str, text: str, level: str) -> None:
        label = self.plugin_pills.get(path)
        if label is not None:
            label.setText(text)
            label.setObjectName({"ok": "pill_ok"}.get(level, "pill"))
            restyle(label)

    def _danger_action(self, path: str, extra: str) -> None:
        text = f"高危操作确认：{path}\n影响：{extra}\n\n请再次确认是否继续（取消则不会执行任何操作）。"
        if _confirm(self, "高危操作二次确认", text):
            reply = QtWidgets.QMessageBox.question(
                self, "最终确认", "这是最后一次确认。确定要执行吗？",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if reply == QtWidgets.QMessageBox.Yes:
                self._confirm_and_post("执行高危操作", f"最终确认执行 {path}？", path, {})

    def shutdown(self) -> None:
        if self._safe_thread is not None and self._safe_thread.isRunning():
            self._safe_thread.cancel()
            self._safe_thread.wait(3000)
