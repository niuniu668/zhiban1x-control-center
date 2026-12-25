"""Device Dashboard page (read-only overview + quick safe actions)."""

from __future__ import annotations

import time
from typing import Any

from PyQt5 import QtCore, QtGui, QtWidgets

from core.config import ADB_SERIAL, RECORDINGS_DIR
from .theme import card, restyle, svg_icon


def kv(label: str, value: str = "--") -> tuple[QtWidgets.QHBoxLayout, QtWidgets.QLabel]:
    row = QtWidgets.QHBoxLayout()
    row.setContentsMargins(0, 3, 0, 3)
    row.setSpacing(8)
    left = QtWidgets.QLabel(label)
    left.setObjectName("hint")
    left.setMinimumWidth(132)
    left.setMaximumWidth(180)
    left.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Preferred)
    left.setToolTip(label)
    right = QtWidgets.QLabel(value)
    right.setWordWrap(True)
    right.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    row.addWidget(left)
    row.addWidget(right, 1)
    return row, right


class DashboardPage(QtWidgets.QScrollArea):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWidgetResizable(True)
        self._base_version = "--"
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)
        self.setWidget(content)

        title = QtWidgets.QLabel("设备总览 · 智伴 1X (GS705B)")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        self.banner = QtWidgets.QLabel("")
        self.banner.setObjectName("banner_warn")
        self.banner.setWordWrap(True)
        self.banner.hide()
        lay.addWidget(self.banner)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(14)
        lay.addLayout(grid)

        # 1. Device & system
        self.card_system = card("设备与系统")
        self.sys_lay = self.card_system.body
        self.sys_values: dict[str, QtWidgets.QLabel] = {}
        for key, label in (
            ("online", "设备在线"), ("model", "型号 / CPU"),
            ("kernel", "内核"), ("cpu", "CPU 使用率"),
            ("mem", "内存 (free/cached/total)"), ("disk", "/var/upgrade 磁盘"),
            ("uptime", "运行时长"), ("battery", "电量 / 充电电压"),
            ("wifi", "Wi-Fi / IP"),
        ):
            row, lab = kv(label)
            self.sys_values[key] = lab
            self.sys_lay.addLayout(row)
            if key == "cpu":
                self.cpu_bar = QtWidgets.QProgressBar()
                self.cpu_bar.setRange(0, 100)
                self.cpu_bar.setTextVisible(False)
                self.sys_lay.addWidget(self.cpu_bar)
        grid.addWidget(self.card_system, 0, 0)

        # 2. Assistant
        self.card_assistant = card("语音助手 (sair)")
        self.asst_lay = self.card_assistant.body
        self.asst_values: dict[str, QtWidgets.QLabel] = {}
        for key, label in (
            ("state", "运行状态"), ("version", "版本 / PID"),
            ("activation", "激活状态 / 激活码"), ("patch", "sair.patched 模式"),
            ("crash", ".boot_crash_count"), ("agent", "sair_agent 连接"),
            ("ws_token", "ws_token（脱敏）"),
        ):
            row, lab = kv(label)
            self.asst_values[key] = lab
            self.asst_lay.addLayout(row)
        self.asst_lay.addStretch(1)
        grid.addWidget(self.card_assistant, 0, 1)

        # 3. PC services health
        self.card_services = card("PC 服务健康")
        self.svc_lay = self.card_services.body
        self.svc_values: dict[str, QtWidgets.QLabel] = {}
        for key, label in (
            ("music", "music-web (18082/18081)"),
            ("agent", "sair_agent / -IP"),
            ("frame", "AI 副屏 (18085)"),
            ("bridge", "DSH Bridge (18083)"),
            ("xwebd", "xwebd / ADB"),
            ("cable", "VB-CABLE 虚拟声卡"),
        ):
            row, lab = kv(label)
            self.svc_values[key] = lab
            self.svc_lay.addLayout(row)
        self.svc_lay.addStretch(1)
        grid.addWidget(self.card_services, 1, 0)

        # 4. Quick actions
        self.card_actions = card("快速操作")
        act_lay = self.card_actions.body
        buttons = [
            ("唤醒助手（低风险）", self._wakeup, "mic"),
            ("中止对话（低风险）", self._abort, "tools"),
            ("打开虚拟麦 / 录音面板", self._goto_mic, "mic"),
            ("打开音乐台", self._goto_music, "music"),
            ("打开副屏预览", self._goto_screen, "screen"),
            ("打开录音文件夹", self._open_recordings, "links"),
        ]
        for text, fn, icon_name in buttons:
            btn = QtWidgets.QPushButton(text)
            btn.setIcon(svg_icon(icon_name, "#1d4ed8", 16))
            btn.setIconSize(QtCore.QSize(16, 16))
            btn.clicked.connect(fn)
            act_lay.addWidget(btn)
        act_lay.addStretch(1)
        grid.addWidget(self.card_actions, 1, 1)

        ctx.signals.device_updated.connect(self._on_device)
        ctx.signals.local_updated.connect(self._on_local)
        ctx.signals.static_updated.connect(self._on_static)
        ctx.signals.mic_state.connect(self._on_mic)
        self._on_device(ctx.device)
        self._on_local(ctx.local)
        self._on_static(ctx.static)

    def _set(self, store: dict[str, QtWidgets.QLabel], key: str, value: Any) -> None:
        store[key].setText("--" if value is None else str(value))

    def _on_device(self, data: dict[str, Any]) -> None:
        sysinfo = data.get("system") or {}
        if isinstance(sysinfo, dict) and sysinfo.get("model"):
            ok = not sysinfo.get("error")
            self._set(self.sys_values, "online", "● 在线" if ok else "● 离线")
            self._set(self.sys_values, "model", f"{sysinfo.get('model')} / {sysinfo.get('cpu', '-')}")
            self._set(self.sys_values, "kernel", sysinfo.get("kernel", "-"))
            cpu = sysinfo.get("cpu_usage", 0)
            self._set(self.sys_values, "cpu", f"{cpu}%")
            self.cpu_bar.setValue(int(cpu or 0))
            self._set(self.sys_values, "mem",
                      f"{sysinfo.get('mem_free_kb', '-')} / {sysinfo.get('mem_cached_kb', '-')} / {sysinfo.get('mem_total_kb', '-')} KB")
            self._set(self.sys_values, "disk",
                      f"已用 {sysinfo.get('disk_used_kb', '-')} / {sysinfo.get('disk_total_kb', '-')} KB")
            up = sysinfo.get("uptime_s", 0)
            self._set(self.sys_values, "uptime", f"{int(up or 0) // 3600}h {(int(up or 0) % 3600) // 60}m")
            self._set(self.sys_values, "battery",
                      f"{sysinfo.get('battery_cap', '-')}% · {self.ctx.static.get('battery_voltage', '-')}")
            self._set(self.sys_values, "wifi",
                      f"{'已连接' if sysinfo.get('wifi_connected') else '未连接'} / {sysinfo.get('wifi_ip', '-')}")
        assistant = data.get("assistant") or {}
        if isinstance(assistant, dict) and assistant.get("state"):
            self._set(self.asst_values, "state", assistant.get("state"))
            self._base_version = f"{assistant.get('version', '-')} / PID {assistant.get('pid', '-')}"
            self._set(self.asst_values, "version", self._base_version)
            self._set(self.asst_values, "activation",
                      f"{'已激活' if assistant.get('activated') else '未激活'} / {assistant.get('activation_code', '-')}")
            self._set(self.asst_values, "ws_token", assistant.get("ws_token", "***"))
        ver = (data.get("version") or {}).get("version", "")
        if ver:
            self._set(self.svc_values, "xwebd", f"xwebd {ver} · ADB {ADB_SERIAL or 'auto'}")

    def _on_local(self, data: dict[str, Any]) -> None:
        status = data.get("music_status") or {}
        agent = status.get("agent") or {} if isinstance(status, dict) else {}
        mismatch = data.get("mismatch") or {}
        if isinstance(status, dict) and status.get("ok"):
            self._set(self.svc_values, "music",
                      f"在线 · {mismatch.get('media_host', '-')}:{status.get('media_port', '-')}")
            seen = agent.get("last_seen_seconds")
            seen_txt = f"{seen:.0f}s 前" if isinstance(seen, (int, float)) else "-"
            self._set(self.svc_values, "agent",
                      f"{'在线' if agent.get('online') else '离线'} · {mismatch.get('robot_source_ip', '-')} · {seen_txt}")
        else:
            self._set(self.svc_values, "music", "离线")
            self._set(self.svc_values, "agent", "未知")
        fstate = data.get("frame_state") or {}
        fmeta = fstate.get("meta") or {} if isinstance(fstate, dict) else {}
        if fmeta:
            last = fmeta.get("robot_last_seen")
            age = f"{max(0, int(time.time() - last))}s 前" if last else "-"
            self._set(self.svc_values, "frame",
                      f"frame_ver={fmeta.get('frame_ver')} · {age} · stale={fstate.get('stale')}")
        else:
            self._set(self.svc_values, "frame", "离线")
        bridge = data.get("bridge_state") or {}
        self._set(self.svc_values, "bridge",
                  "在线 · 18083" if bridge.get("schemaVersion") == 1 else "离线")
        cable = [d for d in self.ctx.sound_devices if "CABLE" in d.get("name", "")]
        self._set(self.svc_values, "cable", f"检测到 {len(cable)} 个 VB-CABLE 端点")
        reasons = mismatch.get("reasons") or []
        if reasons:
            short = "；".join(str(r) for r in reasons)
            tail = "可在音乐台页一键修复" if len(short) < 120 else ""
            self.banner.setText("网络配置提醒：" + short + (f"（{tail}）" if tail else ""))
            self.banner.setObjectName("banner_warn" if agent.get("online") else "banner_bad")
            restyle(self.banner)
            self.banner.show()
        else:
            self.banner.hide()

    def _on_static(self, data: dict[str, Any]) -> None:
        self._set(self.asst_values, "crash", data.get("boot_crash_count", "--"))
        wrapper = data.get("wrapper_files", "")
        patched = "DISABLE_SAIR_PATCH 存在" if "DISABLE_SAIR_PATCH" in wrapper else "patched 环境（无 DISABLE_SAIR_PATCH）"
        golden = " · golden 存在" if "sair_backup" in wrapper else ""
        self._set(self.asst_values, "patch", patched + golden)
        agent_conf = data.get("agent_conf", "")
        if agent_conf:
            first = "; ".join(line.strip() for line in agent_conf.splitlines() if "host=" in line or "port=" in line)
            if first:
                self._set(self.asst_values, "agent", first)
        voltage = data.get("battery_voltage", "")
        if voltage:
            self._set(self.sys_values, "battery", f"{self.sys_values['battery'].text()} / {voltage} μV")

    def _on_mic(self, state) -> None:
        if state.running:
            self._set(self.asst_values, "state", f"{self.asst_values['state'].text()} · 推流中(唤醒词暂停推断)")

    def _wakeup(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self, "唤醒助手", "将向设备发送唤醒指令（低风险，若虚拟麦推流中可能无唤醒效果）。继续？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            self.ctx.signals.message.emit(self._post("/api/assistant/wakeup"))

    def _abort(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self, "中止对话", "将中止设备当前对话（低风险）。继续？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            self.ctx.signals.message.emit(self._post("/api/assistant/abort"))

    def _post(self, path: str) -> str:
        try:
            resp = self.ctx.xwebd.request("POST", path, {})
            return f"{path}: status={getattr(resp, 'status', 'ok')} {getattr(resp, 'payload', '')}"
        except Exception as exc:
            return f"{path} 失败: {exc}"

    def _goto_mic(self) -> None:
        from .main_window import MainWindow
        win = self.window()
        if isinstance(win, MainWindow):
            win.switch_page("mic")

    def _goto_music(self) -> None:
        from .main_window import MainWindow
        win = self.window()
        if isinstance(win, MainWindow):
            win.switch_page("music")

    def _goto_screen(self) -> None:
        from .main_window import MainWindow
        win = self.window()
        if isinstance(win, MainWindow):
            win.switch_page("screen")

    def _open_recordings(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(RECORDINGS_DIR)))
