"""Music & Speaker page: health bar + embedded music-web (with full native fallback) + config repair."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from PyQt5 import QtCore, QtGui, QtWidgets

from core import local_services as ls
from core.config import MUSIC_BASE_URL, MUSIC_CONFIG, MUSIC_START_PS1, MUSIC_STOP_PS1, redact
from .theme import card, restyle

try:
    from PyQt5.QtWebEngineWidgets import QWebEnginePage, QWebEngineProfile, QWebEngineView
    WEBENGINE_AVAILABLE = True
except Exception:
    QWebEnginePage = QWebEngineProfile = QWebEngineView = None
    WEBENGINE_AVAILABLE = False


class _RepairSignals(QtCore.QObject):
    finished = QtCore.pyqtSignal(dict)


class _RepairWorker(QtCore.QRunnable):
    def __init__(self, updates: dict[str, str]) -> None:
        super().__init__()
        self.updates = updates
        self.signals = _RepairSignals()

    def run(self) -> None:
        result: dict[str, Any] = {"ok": False, "updates": self.updates}
        try:
            if MUSIC_CONFIG.is_file():
                result["update"] = ls.atomic_update_music_config(self.updates, create_backup=True)
            result["restart"] = ls.restart_music_web()
            status = None
            online = False
            for _ in range(20):
                time.sleep(1.0)
                try:
                    status = ls.get_music_status(timeout=3.0)
                    agent = status.get("agent") or {}
                    if (status.get("media_host") == self.updates.get("media_host")
                            and status.get("robot_source_ip") == self.updates.get("robot_source_ip")):
                        result["status"] = status
                    online = bool(agent.get("online"))
                    if online:
                        break
                except Exception:
                    continue
            result["status"] = status
            result["agent_online"] = online
            result["ok"] = bool(status and status.get("media_host") == self.updates.get("media_host")
                                and status.get("robot_source_ip") == self.updates.get("robot_source_ip"))
            try:
                from core.xwebd_client import XwebdClient
                result["agent_log_tail"] = XwebdClient().run_static_readonly(
                    "tail -n 3 /var/upgrade/sair_agent.log", timeout=4.0)
            except Exception:
                result["agent_log_tail"] = ""
        except Exception as exc:
            result["error"] = redact(str(exc))
        self.signals.finished.emit(result)


class MusicPage(QtWidgets.QWidget):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self._repair_worker: _RepairWorker | None = None
        self._repairing = False
        self._web_loaded = False
        self._web_failed = False
        self._web_attempted = False
        self._web_profile = None
        self._web_page = None
        self._web_timer = QtCore.QTimer(self)
        self._web_timer.setSingleShot(True)
        self._web_timer.timeout.connect(self._web_watchdog)
        self.webview: QWebEngineView | None = None
        self.fallback_widget: QtWidgets.QWidget | None = None

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(10)

        title = QtWidgets.QLabel("网络播放器 / 音乐台")
        title.setObjectName("pageTitle")
        lay.addWidget(title)

        health = card("网络与健康状态")
        hl = health.body
        self.health_line1 = QtWidgets.QLabel("正在读取 18082/api/status …")
        self.health_line1.setWordWrap(True)
        self.health_line2 = QtWidgets.QLabel("")
        self.health_line2.setObjectName("hint")
        self.health_line2.setWordWrap(True)
        hl.addWidget(self.health_line1)
        hl.addWidget(self.health_line2)
        self.banner = QtWidgets.QLabel("")
        self.banner.setObjectName("banner_warn")
        self.banner.setWordWrap(True)
        self.banner.hide()
        hl.addWidget(self.banner)
        btn_row = QtWidgets.QHBoxLayout()
        self.fix_btn = QtWidgets.QPushButton("一键修复配置并重启音乐台")
        self.fix_btn.setProperty("primary", True)
        self.fix_btn.clicked.connect(self._open_repair_dialog)
        self.restart_btn = QtWidgets.QPushButton("仅重启音乐台")
        self.restart_btn.clicked.connect(self._restart_only)
        self.open_browser_btn = QtWidgets.QPushButton("在浏览器打开")
        self.open_browser_btn.clicked.connect(self._open_browser)
        self.fw_btn = QtWidgets.QPushButton("防火墙检查提示")
        self.fw_btn.clicked.connect(self._firewall_hint)
        for b in (self.fix_btn, self.restart_btn, self.open_browser_btn, self.fw_btn):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        hl.addLayout(btn_row)
        lay.addWidget(health)

        self.mode_label = QtWidgets.QLabel("")
        self.mode_label.setObjectName("hint")
        lay.addWidget(self.mode_label)

        if WEBENGINE_AVAILABLE:
            try:
                # Isolated in-memory profile prevents concurrent QtWebEngine cookie/cache locks.
                self._web_profile = QWebEngineProfile("ZhibanMusic", self)
                self._web_profile.setHttpCacheType(QWebEngineProfile.MemoryHttpCache)
                self._web_profile.setPersistentCookiesPolicy(QWebEngineProfile.NoPersistentCookies)
                self.webview = QWebEngineView(self)
                self._web_page = QWebEnginePage(self._web_profile, self.webview)
                self.webview.setPage(self._web_page)
                self.webview.loadFinished.connect(self._web_load_finished)
                self.webview.page().renderProcessTerminated.connect(self._web_render_terminated)
                self.webview.setHtml(
                    "<html><body style='background:#f4f6fa;font-family:Microsoft YaHei UI;"
                    "color:#64748b;display:flex;align-items:center;justify-content:center;"
                    "height:100vh;margin:0'>等待音乐台服务就绪…</body></html>"
                )
                lay.addWidget(self.webview, 1)
            except Exception as exc:
                self.webview = None
                self.mode_label.setText(f"QWebEngineView 创建失败，使用原生播放器：{type(exc).__name__}")
        if self.webview is None:
            self._install_fallback(lay)

        ctx.signals.local_updated.connect(self._on_local)
        self._on_local(ctx.local)

    def _open_browser(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(MUSIC_BASE_URL + "/"))

    def _web_load(self) -> None:
        if self.webview is not None and not self._web_loaded and not self._repairing:
            if not self._web_attempted:
                self._web_attempted = True
                self.webview.setUrl(QtCore.QUrl(MUSIC_BASE_URL + "/"))
                self._web_timer.start(8000)

    def _web_watchdog(self) -> None:
        if self._repairing or self._web_loaded:
            return
        self._switch_to_native("音乐台内嵌网页加载超时，已切换原生精简播放器")

    def set_visible_page(self, visible: bool) -> None:
        if visible and self.webview is not None and not self._web_loaded and not self._web_failed:
            self._web_load()

    def _web_load_finished(self, ok: bool) -> None:
        if self._repairing or self.webview is None:
            return
        if not ok:
            self._switch_to_native("音乐台网页加载失败，已切换原生精简播放器")
            return
        self.webview.page().runJavaScript(
            "document.body ? document.body.innerText.length : 0",
            lambda length: self._on_web_content_check(int(length or 0)),
        )

    def _on_web_content_check(self, length: int) -> None:
        if self._repairing or self.webview is None:
            return
        if length > 10:
            self._web_loaded = True
            self._web_failed = False
            self._web_timer.stop()
            self.mode_label.setText("已内嵌音乐台网页（智伴1X 点歌台）")
            if self.fallback_widget is not None:
                self.fallback_widget.hide()
            if self.webview is not None:
                self.webview.show()
        else:
            self._switch_to_native("音乐台网页无有效内容，已切换原生精简播放器")

    def _web_render_terminated(self, *_args) -> None:
        if not self._repairing:
            self._switch_to_native("QtWebEngine 渲染进程异常退出，已切换原生精简播放器")

    def _switch_to_native(self, reason: str) -> None:
        self._web_failed = True
        self._web_timer.stop()
        if self.webview is not None:
            self.webview.hide()
        self.mode_label.setText(reason)
        if self.fallback_widget is None:
            self._install_fallback(self.layout())
        else:
            self.fallback_widget.show()

    def _install_fallback(self, lay: QtWidgets.QLayout) -> None:
        box = card("原生精简播放器（搜索 / 随机 / 点播 / 上传 / 投送）")
        bl = box.body
        row1 = QtWidgets.QHBoxLayout()
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("输入歌曲关键词，回车搜索")
        self.search_edit.returnPressed.connect(self._fallback_search)
        search_btn = QtWidgets.QPushButton("搜索")
        search_btn.setProperty("primary", True)
        search_btn.clicked.connect(self._fallback_search)
        random_btn = QtWidgets.QPushButton("随机 20 首")
        random_btn.clicked.connect(self._fallback_random)
        row1.addWidget(self.search_edit, 1)
        row1.addWidget(search_btn)
        row1.addWidget(random_btn)
        bl.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("播放 / 上传"))
        for text, fn in (("停止播放", self._fallback_stop), ("上传 MP3/WAV", self._fallback_upload)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row2.addWidget(b)
        row2.addWidget(QtWidgets.QLabel("  |  "))
        row2.addWidget(QtWidgets.QLabel("电脑声音投送"))
        for text, fn in (("开始投送", self._fallback_live_start), ("停止投送", self._fallback_live_stop)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row2.addWidget(b)
        row2.addStretch(1)
        open_btn = QtWidgets.QPushButton("打开完整版 ↗")
        open_btn.clicked.connect(self._open_browser)
        row2.addWidget(open_btn)
        bl.addLayout(row2)

        tabs = QtWidgets.QTabWidget()
        self.song_list = QtWidgets.QListWidget()
        self.song_list.itemDoubleClicked.connect(self._fallback_play_song)
        self.upload_list = QtWidgets.QListWidget()
        self.upload_list.itemDoubleClicked.connect(self._fallback_play_upload)
        tabs.addTab(self.song_list, "搜索 / 随机结果")
        tabs.addTab(self.upload_list, "已上传文件")
        bl.addWidget(tabs, 1)
        self.fallback_status = QtWidgets.QLabel("就绪 · 双击歌曲点播")
        self.fallback_status.setObjectName("hint")
        self.fallback_status.setFixedHeight(22)
        bl.addWidget(self.fallback_status)
        lay.addWidget(box, 1)
        self.fallback_widget = box
        self._fallback_load_uploads()
        status = (self.ctx.local.get("music_status") or {})
        if status.get("ok"):
            self._fallback_random()
        else:
            placeholder = QtWidgets.QListWidgetItem("尚未加载歌曲 — 服务就绪后可点击「随机 20 首」或输入关键词搜索")
            placeholder.setFlags(QtCore.Qt.NoItemFlags)
            self.song_list.addItem(placeholder)

    def _status(self, text: str) -> None:
        if hasattr(self, "fallback_status"):
            self.fallback_status.setText(redact(text))

    def _on_local(self, data: dict[str, Any]) -> None:
        status = data.get("music_status") or {}
        mismatch = data.get("mismatch") or {}
        live = data.get("music_live") or {}
        if not isinstance(status, dict) or not status.get("ok"):
            self.health_line1.setText("● music-web (18082) 离线")
            self.health_line2.setText("可点击「仅重启音乐台」启动，或在音乐台页执行一键修复配置。")
            self.banner.hide()
            return
        agent = status.get("agent") or {}
        stats = agent.get("stats") or {}
        seen = agent.get("last_seen_seconds")
        seen_txt = f"{seen:.0f}s 前" if isinstance(seen, (int, float)) else "-"
        self.health_line1.setText(
            f"● music-web 在线 · media_host {status.get('media_host')}:{status.get('media_port')} · "
            f"robot_source_ip {status.get('robot_source_ip')}"
        )
        self.health_line2.setText(
            f"agent.online={agent.get('online')} · last_seen={seen_txt} · "
            f"via_agent={stats.get('via_agent', 0)} / via_adb={stats.get('via_adb', 0)} · "
            f"投送={live.get('state_text', live.get('state', '未投送'))}"
        )
        reasons = mismatch.get("reasons") or []
        if reasons:
            self.banner.setText("网络配置不一致：" + "；".join(str(r) for r in reasons))
            self.banner.setObjectName("banner_warn" if agent.get("online") else "banner_bad")
            restyle(self.banner)
            self.banner.show()
        else:
            self.banner.hide()
        if not self._repairing and self.webview is not None and not self._web_loaded and not self._web_failed:
            self._web_load()

    def _repair_updates(self) -> dict[str, str]:
        mismatch = self.ctx.local.get("mismatch") or {}
        status = self.ctx.local.get("music_status") or {}
        robot_ip = (self.ctx.device.get("system") or {}).get("wifi_ip") or mismatch.get("expected_robot_source_ip") or ""
        local_ip = (mismatch.get("expected_media_host")
                    or self.ctx.local.get("detected_local_ip") or "")
        if not local_ip and robot_ip:
            try:
                local_ip = ls.detect_local_ip_for(robot_ip)
            except Exception:
                local_ip = ""
        updates: dict[str, str] = {}
        if local_ip and status.get("media_host") != local_ip:
            updates["media_host"] = local_ip
        if robot_ip and status.get("robot_source_ip") != robot_ip:
            updates["robot_source_ip"] = robot_ip
        return updates

    def _open_repair_dialog(self) -> None:
        updates = self._repair_updates()
        if not updates:
            QtWidgets.QMessageBox.information(self, "无需修复", "当前未检测到 IP 不一致，无需修改配置。")
            return
        current = self.ctx.local.get("mismatch") or {}
        lines = [f"将仅修改 {MUSIC_CONFIG} 的以下字段：", ""]
        for key, new in updates.items():
            lines.append(f"  {key}: {current.get(key, '?')} → {new}")
        lines += ["", "其他字段（含 navidrome_*、agent_key、ssh_host、adb_path）保持不变。",
                  "执行前自动备份为 config.json.bak-时间戳，并重启 music-web。"]
        reply = QtWidgets.QMessageBox.question(
            self, "确认修复网络配置", "\n".join(lines),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            self._run_repair(updates)

    def _run_repair(self, updates: dict[str, str]) -> None:
        self._repairing = True
        self.fix_btn.setEnabled(False)
        self.fix_btn.setText("修复中（备份 + 重启 + 观察 20s）…")
        worker = _RepairWorker(updates)
        self._repair_worker = worker

        def on_done(result: dict[str, Any]) -> None:
            self._repairing = False
            self.fix_btn.setEnabled(True)
            self.fix_btn.setText("一键修复配置并重启音乐台")
            if result.get("ok"):
                msg = (f"修复完成：media_host={updates.get('media_host')}, "
                       f"robot_source_ip={updates.get('robot_source_ip')}\n"
                       f"备份：{result.get('update', {}).get('backup', '-')}\n"
                       f"agent.online={result.get('agent_online')}")
                if not result.get("agent_online"):
                    msg += "\n\n注意：agent 仍未上线，请检查 Windows 防火墙 TCP 18081 入站规则；未改动系统安全设置。"
                if result.get("agent_log_tail"):
                    msg += "\n\nsair_agent.log 末尾：\n" + result["agent_log_tail"]
                QtWidgets.QMessageBox.information(self, "修复结果", msg)
                self._web_loaded = False
                self._web_failed = False
                self._web_attempted = False
                if self.webview is not None:
                    self.webview.show()
                    self._web_load()
            else:
                QtWidgets.QMessageBox.warning(
                    self, "修复失败", f"错误：{result.get('error', '未达到预期状态')}\n"
                    "可用备份文件 config.json.bak-* 回滚并重启 music-web。")
            self.ctx.signals.message.emit("音乐台配置修复流程结束")
            self.ctx.refresh_static_async()

        worker.signals.finished.connect(on_done)
        QtCore.QThreadPool.globalInstance().start(worker)

    def _restart_only(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self, "重启音乐台", f"将调用 {MUSIC_STOP_PS1} 与 {MUSIC_START_PS1} 重启 music-web。继续？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            try:
                out = ls.restart_music_web()
                self.ctx.signals.message.emit(f"music-web 重启完成: {out[:160]}")
                self._web_loaded = False
                self._web_failed = False
                self._web_attempted = False
                self._web_load()
            except Exception as exc:
                self.ctx.signals.message.emit(f"重启失败: {exc}")

    def _firewall_hint(self) -> None:
        robot_ip = (self.ctx.device.get("system") or {}).get("wifi_ip") or "机器人当前 Wi-Fi IP"
        mismatch = self.ctx.local.get("mismatch") or {}
        local_ip = mismatch.get("expected_media_host") or self.ctx.local.get("detected_local_ip") or "<你的 PC 局域网 IP>"
        QtWidgets.QMessageBox.information(
            self, "防火墙排查提示",
            "若修复配置后 agent.online 仍为 false，请只读检查 Windows 防火墙是否放行 "
            f"TCP 18081 入站（来源 {robot_ip}，即机器人当前 Wi-Fi IP）。\n\n"
            "控制中心不会自动修改防火墙设置，也不会改动机器人端配置。\n"
            f"机器人 /var/upgrade/sair_agent.conf 应指向 {local_ip}:18081（<你的 PC 局域网 IP>:18081）。")

    def _api(self, path: str, method: str = "GET", payload: dict | None = None, timeout: float = 8.0) -> dict:
        return ls.http_json(MUSIC_BASE_URL + path, method=method, payload=payload, timeout=timeout)

    def _fallback_search(self) -> None:
        q = self.search_edit.text().strip()
        if not q:
            self._status("请输入关键词")
            return
        try:
            data = self._api("/api/search?q=" + quote(q))
            self._populate_songs(data.get("songs", []))
            self._status(f"✓ 找到 {self.song_list.count()} 首 · 双击歌曲点播")
        except Exception as exc:
            self._status(f"搜索失败: {exc}")

    def _fallback_random(self) -> None:
        try:
            data = self._api("/api/random")
            self._populate_songs(data.get("songs", []))
            self._status(f"✓ 随机加载 {self.song_list.count()} 首 · 双击歌曲点播")
        except Exception as exc:
            self._status(f"随机失败: {exc}")

    def _populate_songs(self, songs: list[dict[str, Any]]) -> None:
        self.song_list.clear()
        for song in songs:
            item = QtWidgets.QListWidgetItem(
                f"{song.get('title', '?')} — {song.get('artist', '')} [{str(song.get('suffix', '')).upper()}]")
            item.setData(QtCore.Qt.UserRole, {"kind": "navidrome", "id": song.get("id")})
            self.song_list.addItem(item)
        if not songs:
            placeholder = QtWidgets.QListWidgetItem("暂无歌曲 — 点击「随机 20 首」或输入关键词搜索")
            placeholder.setFlags(QtCore.Qt.NoItemFlags)
            self.song_list.addItem(placeholder)

    def _fallback_load_uploads(self) -> None:
        if not hasattr(self, "upload_list"):
            return
        try:
            data = self._api("/api/uploads")
            self.upload_list.clear()
            for f in data.get("uploads", []):
                item = QtWidgets.QListWidgetItem(
                    f"{f.get('name', '?')} [{(f.get('ext') or '').upper()}] {f.get('size', 0) / 1048576:.1f}MB")
                item.setData(QtCore.Qt.UserRole, {"kind": "upload", "upload_id": f.get("id")})
                self.upload_list.addItem(item)
        except Exception:
            pass

    def _fallback_play_song(self, item) -> None:
        self._play_payload(item.data(QtCore.Qt.UserRole), item.text())

    def _fallback_play_upload(self, item) -> None:
        self._play_payload(item.data(QtCore.Qt.UserRole), item.text())

    def _play_payload(self, payload: dict | None, label: str) -> None:
        try:
            res = self._api("/api/play", method="POST", payload=payload)
            self._status(f"点播{'成功' if res.get('ok') else '失败'}：{res.get('message') or res.get('error')} · {label}")
        except Exception as exc:
            self._status(f"点播失败: {exc}")

    def _fallback_stop(self) -> None:
        try:
            res = self._api("/api/stop", method="POST")
            self._status(f"停止：{res.get('message') or res.get('error')}")
        except Exception as exc:
            self._status(f"停止失败: {exc}")

    def _fallback_live_start(self) -> None:
        try:
            res = self._api("/api/live/start", method="POST")
            self._status(f"投送：{res.get('message') or res.get('error')}")
        except Exception as exc:
            self._status(f"投送失败: {exc}")

    def _fallback_live_stop(self) -> None:
        try:
            res = self._api("/api/live/stop", method="POST")
            self._status(f"停止投送：{res.get('message') or res.get('error')}")
        except Exception as exc:
            self._status(f"停止投送失败: {exc}")

    def _fallback_upload(self) -> None:
        import requests

        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(self, "选择音频文件", "", "音频 (*.mp3 *.wav *.flac *.m4a)")
        if not chosen:
            return
        try:
            with Path(chosen).open("rb") as fh:
                resp = requests.post(MUSIC_BASE_URL + "/api/upload", files={"file": fh}, timeout=60)
            data = resp.json()
            self._status(f"上传{'成功' if data.get('ok') else '失败'}：{data.get('name') or data.get('error')}")
            self._fallback_load_uploads()
        except Exception as exc:
            self._status(f"上传失败: {exc}")

    def shutdown(self) -> None:
        if self.webview is not None:
            try:
                self.webview.stop()
                self.webview.setPage(None)
            except Exception:
                pass
        if self._web_page is not None:
            try:
                self._web_page.deleteLater()
            except Exception:
                pass
            self._web_page = None
        if self._web_profile is not None:
            try:
                self._web_profile.deleteLater()
            except Exception:
                pass
            self._web_profile = None
