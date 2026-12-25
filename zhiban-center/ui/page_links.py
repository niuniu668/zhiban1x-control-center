"""Quick Links & About page."""

from __future__ import annotations

from PyQt5 import QtCore, QtGui, QtWidgets

from core.config import (
    ADB_SERIAL,
    APP_ROOT,
    DESKTOP_SHORTCUT,
    FRAME_BASE_URL,
    FRAME_RUN_DIR,
    LOGS_DIR,
    MUSIC_BASE_URL,
    MUSIC_LOGS_DIR,
    RECORDINGS_DIR,
    ROBOT_MIC_DIR,
)
from .theme import card, pill, svg_icon


class LinksPage(QtWidgets.QScrollArea):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)
        self.setWidget(content)

        title = QtWidgets.QLabel("快捷入口与关于")
        title.setObjectName("pageTitle")
        lay.addWidget(title)

        links = card("常用网页与目录")
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(10)
        entries = [
            ("打开音乐台网页 (18082)", MUSIC_BASE_URL + "/", True, "music"),
            ("打开 AI 副屏预览 (18085)", FRAME_BASE_URL + "/", True, "screen"),
            ("打开录音保存目录", str(RECORDINGS_DIR), False, "mic"),
            ("打开 robot-mic 目录", str(ROBOT_MIC_DIR), False, "tools"),
            ("打开控制中心日志目录", str(LOGS_DIR), False, "links"),
            ("打开 music-web 日志目录", str(MUSIC_LOGS_DIR), False, "links"),
            ("打开副屏运行目录", str(FRAME_RUN_DIR), False, "screen"),
            ("检查 / 重建桌面快捷方式", "", False, "dashboard"),
        ]
        for idx, (text, target, is_url, icon_name) in enumerate(entries):
            row, col = divmod(idx, 2)
            btn = QtWidgets.QPushButton()
            btn.setMinimumHeight(56)
            btn.setText(f"  {text}\n  {target or str(DESKTOP_SHORTCUT)}")
            btn.setToolTip(target or str(DESKTOP_SHORTCUT))
            btn.setIcon(svg_icon(icon_name, "#1d4ed8", 18))
            btn.setIconSize(QtCore.QSize(18, 18))
            if is_url:
                btn.clicked.connect(lambda _c=False, t=target: self._open(t, True))
            elif target:
                btn.clicked.connect(lambda _c=False, t=target: self._open(t, False))
            else:
                btn.clicked.connect(self._check_shortcut)
            grid.addWidget(btn, row, col)
        links.body.addLayout(grid)
        lay.addWidget(links)

        about = card("版本信息与安全约束")
        al = about.body
        header = QtWidgets.QLabel(f"智伴控制中心 v1.0 · 目标设备：智伴 1X (GS705B) / ADB {ADB_SERIAL or 'auto'}")
        header.setStyleSheet("font-weight:700; color:#0f172a;")
        al.addWidget(header)
        rows = [
            ("ADB 安全", "严禁向 adb shell 传递含双引号的命令，严禁 ps w，严禁 adb forward tcp:19876。"),
            ("xwebd 通道", "设备 GET 使用 BusyBox wget；POST/PUT 使用 nc 127.0.0.1 8080 + 固定请求文件。"),
            ("凭据脱敏", "ws_token / navidrome_password / agent_key / frame.token 在界面与日志中统一掩码。"),
            ("高危路由", "/api/reboot、/api/poweroff、/api/assistant/deploy|update|upgrade|uninstall|activate 严格隐藏。"),
            ("隔离边界", f"全部新代码位于 {APP_ROOT}，不修改机器人固件或既有服务源码。"),
        ]
        for label, text in rows:
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 3, 0, 3)
            p = pill(label, "info")
            p.setMinimumWidth(92)
            val = QtWidgets.QLabel(text)
            val.setWordWrap(True)
            val.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            row.addWidget(p)
            row.addWidget(val, 1)
            al.addLayout(row)
        lay.addWidget(about)
        lay.addStretch(1)

    def _open(self, target: str, is_url: bool) -> None:
        url = QtCore.QUrl(target) if is_url else QtCore.QUrl.fromLocalFile(target)
        QtGui.QDesktopServices.openUrl(url)

    def _check_shortcut(self) -> None:
        exists = DESKTOP_SHORTCUT.is_file()
        script = APP_ROOT / "create_shortcut.ps1"
        if exists:
            self.ctx.signals.message.emit(f"桌面快捷方式存在：{DESKTOP_SHORTCUT}")
        elif script.is_file():
            import subprocess
            from core.config import POWERSHELL_EXE
            subprocess.run([str(POWERSHELL_EXE), "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", str(script)], timeout=15)
            self.ctx.signals.message.emit(f"已重建快捷方式：{DESKTOP_SHORTCUT}")
        else:
            self.ctx.signals.message.emit("快捷方式不存在且重建脚本缺失")
