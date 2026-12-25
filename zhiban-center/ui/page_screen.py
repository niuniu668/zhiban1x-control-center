"""AI Secondary Screen page: 800x480 preview and health metrics (read-only by default)."""

from __future__ import annotations

import time
from typing import Any

from PyQt5 import QtCore, QtGui, QtWidgets

from core import local_services as ls
from core.config import FRAME_BASE_URL, FRAME_START_PS1
from .theme import card, restyle


class _PreviewFetch(QtCore.QRunnable):
    def __init__(self, callback) -> None:
        super().__init__()
        self.callback = callback

    def run(self) -> None:
        try:
            self.callback(ls.get_frame_preview(timeout=2.0), None)
        except Exception as exc:
            self.callback(None, str(exc))


class ScreenPage(QtWidgets.QScrollArea):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWidgetResizable(True)
        self._visible = False
        self._fetching = False
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)
        self.setWidget(content)

        title = QtWidgets.QLabel("AI 副屏 · 800×480 RGB565 实时预览")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        self.banner = QtWidgets.QLabel("")
        self.banner.setObjectName("banner_warn")
        self.banner.setWordWrap(True)
        self.banner.hide()
        lay.addWidget(self.banner)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(14)
        preview_card = card("实时预览（仅本页可见时 1s 刷新）")
        pv_lay = preview_card.body
        self.preview_label = QtWidgets.QLabel("等待预览帧…")
        self.preview_label.setMinimumSize(640, 384)
        self.preview_label.setAlignment(QtCore.Qt.AlignCenter)
        self.preview_label.setStyleSheet("background:#0f172a;color:#94a3b8;border-radius:8px;padding:0;margin:0;")
        pv_lay.addWidget(self.preview_label, 1)
        top.addWidget(preview_card, 3)

        info_card = card("健康指标与会话")
        self.info_lay = info_card.body
        self.meta_values: dict[str, QtWidgets.QLabel] = {}
        for key, label in (
            ("frame_ver", "frame_ver"), ("frame_bytes", "frame_bytes (期望 768000)"),
            ("robot_last_seen", "robot_last_seen"), ("stale", "stale"),
            ("source", "source"), ("source_error", "source_error"),
            ("rotate", "rotate"), ("session", "当前 DSH 会话"),
            ("task", "当前任务摘要"),
        ):
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 3, 0, 3)
            left = QtWidgets.QLabel(label)
            left.setObjectName("hint")
            left.setMinimumWidth(140)
            left.setMaximumWidth(190)
            left.setToolTip(label)
            lab = QtWidgets.QLabel("--")
            lab.setWordWrap(True)
            self.meta_values[key] = lab
            row.addWidget(left)
            row.addWidget(lab, 1)
            self.info_lay.addLayout(row)
        self.toggle_btn = QtWidgets.QPushButton("切换隐私隐藏 (hide_content)")
        self.toggle_btn.clicked.connect(self._toggle_privacy)
        self.info_lay.addWidget(self.toggle_btn)
        self.open_btn = QtWidgets.QPushButton("打开预览网页 (18085)")
        self.open_btn.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(FRAME_BASE_URL + "/")))
        self.info_lay.addWidget(self.open_btn)
        self.start_btn = QtWidgets.QPushButton("启动副屏帧服务")
        self.start_btn.clicked.connect(self._start_frame_server)
        self.info_lay.addWidget(self.start_btn)
        self.info_lay.addStretch(1)
        top.addWidget(info_card, 2)
        lay.addLayout(top, 1)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh_preview)
        ctx.signals.local_updated.connect(self._on_local)
        self._on_local(ctx.local)

    def set_visible_page(self, visible: bool) -> None:
        self._visible = visible
        if visible:
            self.refresh_preview()
            self.timer.start()
        else:
            self.timer.stop()

    def _on_local(self, data: dict[str, Any]) -> None:
        health = data.get("frame_healthz") or {}
        state = data.get("frame_state") or {}
        meta = state.get("meta") or {}
        if not health.get("ok"):
            self.banner.setText("副屏帧服务 18085 未运行；机器人将无法拉取 18084/frame.rgb565。可点击下方「启动副屏帧服务」。")
            self.banner.setObjectName("banner_bad")
            restyle(self.banner)
            self.banner.show()
            self.start_btn.setVisible(FRAME_START_PS1.is_file())
        else:
            self.banner.hide()
            self.start_btn.setVisible(False)
        self.meta_values["frame_ver"].setText(str(meta.get("frame_ver", health.get("frame_ver", "-"))))
        self.meta_values["frame_bytes"].setText(str(meta.get("frame_bytes", health.get("frame_bytes", "-"))))
        last = meta.get("robot_last_seen")
        age = f"{max(0, int(time.time() - last))} 秒前" if last else "-"
        self.meta_values["robot_last_seen"].setText(age)
        self.meta_values["stale"].setText(str(state.get("stale", False)))
        self.meta_values["source"].setText(str(meta.get("source", "-")))
        self.meta_values["source_error"].setText(str(meta.get("source_error") or "-"))
        self.meta_values["rotate"].setText(str(meta.get("rotate", "-")))
        session = state.get("session") or {}
        self.meta_values["session"].setText(str(session.get("title") or state.get("title") or "-"))
        self.meta_values["task"].setText(str(session.get("current_task") or state.get("current_task") or "-"))
        hidden = bool(meta.get("hide_content", False))
        self.toggle_btn.setText("取消隐私隐藏" if hidden else "开启隐私隐藏")

    def refresh_preview(self) -> None:
        if self._fetching or not self._visible:
            return
        self._fetching = True
        QtCore.QThreadPool.globalInstance().start(_PreviewFetch(self._on_preview))

    def _on_preview(self, data: bytes | None, error: str | None) -> None:
        self._fetching = False
        if data:
            pix = QtGui.QPixmap()
            if pix.loadFromData(data, "PNG"):
                scaled = pix.scaled(self.preview_label.width() - 4, self.preview_label.height() - 4,
                                    QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                self.preview_label.setPixmap(scaled)
                return
        self.preview_label.setText(f"预览不可用：{error or '无数据'}")

    def _toggle_privacy(self) -> None:
        meta = (self.ctx.local.get("frame_state") or {}).get("meta") or {}
        current = bool(meta.get("hide_content", False))
        reply = QtWidgets.QMessageBox.question(
            self, "隐私隐藏",
            f"将副屏 hide_content 切换为 {not current}（可逆展示开关）。继续？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            try:
                res = ls.set_frame_hide_content(not current)
                self.ctx.signals.message.emit(f"副屏 hide_content 已设为 {not current}: {res}")
            except Exception as exc:
                self.ctx.signals.message.emit(f"切换失败: {exc}")

    def _start_frame_server(self) -> None:
        try:
            rc, out = ls._run_powershell(FRAME_START_PS1, timeout=30.0)
            self.ctx.signals.message.emit(f"副屏帧服务启动 rc={rc}: {out[:200]}")
        except Exception as exc:
            self.ctx.signals.message.emit(f"启动失败: {exc}")

    def shutdown(self) -> None:
        self.timer.stop()
