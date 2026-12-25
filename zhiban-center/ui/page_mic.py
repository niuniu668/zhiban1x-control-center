"""Mic & Recorder page: virtual microphone, live level meter, WAV recording and library."""

from __future__ import annotations

import time
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

from core.audio_player import delete_recording, list_recordings
from core.config import DESKTOP_DIR, RECORDINGS_DIR, redact
from core.mic_manager import MicState
from .theme import card, pill, restyle, svg_icon


class MicPage(QtWidgets.QScrollArea):
    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.recordings_dir = RECORDINGS_DIR
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 16)
        lay.setSpacing(12)
        self.setWidget(content)

        title = QtWidgets.QLabel("录音与虚拟麦克风")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        hint = QtWidgets.QLabel(
            "连接推流期间 mic_tee 会自动暂停设备唤醒词，停止推流后自动恢复；"
            "本页与 work\\robot-mic\\start_robot_mic.cmd 互斥，请勿同时开启。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(14)
        control = card("推流控制")
        cl = control.body
        self.start_btn = QtWidgets.QPushButton("开启虚拟麦 / 开始推流")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setMinimumHeight(40)
        self.start_btn.clicked.connect(self._toggle_stream)
        cl.addWidget(self.start_btn)
        self.wake_pill = pill("唤醒词：未连接（依据连接状态推断）")
        cl.addWidget(self.wake_pill, 0, QtCore.Qt.AlignLeft)

        dev_row = QtWidgets.QHBoxLayout()
        dev_row.addWidget(QtWidgets.QLabel("输出设备："))
        self.device_combo = QtWidgets.QComboBox()
        self.device_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        candidates = [d for d in ctx.sound_devices if "CABLE Input" in d.get("name", "") and d.get("max_output_channels", 0) > 0]
        for d in candidates or [{"name": "CABLE Input"}]:
            self.device_combo.addItem(d["name"], d["name"])
        self.device_combo.setToolTip(self.device_combo.currentText())
        dev_row.addWidget(self.device_combo, 1)
        cl.addLayout(dev_row)

        opt_row = QtWidgets.QHBoxLayout()
        self.rec_only_cb = QtWidgets.QCheckBox("仅录音，不开虚拟麦")
        self.mock_cb = QtWidgets.QCheckBox("模拟 440Hz 测试（--mock，19877）")
        opt_row.addWidget(self.rec_only_cb)
        opt_row.addWidget(self.mock_cb)
        cl.addLayout(opt_row)

        dir_row = QtWidgets.QHBoxLayout()
        self.dir_label = QtWidgets.QLabel(str(self.recordings_dir))
        self.dir_label.setObjectName("hint")
        dir_row.addWidget(self.dir_label, 1)
        for text, fn in (("默认目录", lambda: self._set_dir(RECORDINGS_DIR)),
                         ("桌面", lambda: self._set_dir(DESKTOP_DIR)),
                         ("选择…", self._choose_dir)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            dir_row.addWidget(b)
        cl.addLayout(dir_row)
        top.addWidget(control, 5)

        meter = card("实时电平与帧统计")
        ml = meter.body
        rms_row = QtWidgets.QHBoxLayout()
        rms_row.addWidget(QtWidgets.QLabel("RMS 电平"))
        rms_row.addStretch(1)
        self.rms_text = QtWidgets.QLabel("-120.0 dBFS")
        self.rms_text.setObjectName("monoHint")
        rms_row.addWidget(self.rms_text)
        ml.addLayout(rms_row)
        self.rms_bar = QtWidgets.QProgressBar()
        self.rms_bar.setRange(-60, 0)
        self.rms_bar.setValue(-60)
        self.rms_bar.setTextVisible(False)
        ml.addWidget(self.rms_bar)
        self.peak_label = QtWidgets.QLabel("待机中 · 推流后显示电平")
        self.peak_label.setObjectName("metricSmall")
        self.peak_label.setWordWrap(True)
        ml.addWidget(self.peak_label)
        self.clip_pill = pill("削波：无")
        ml.addWidget(self.clip_pill, 0, QtCore.Qt.AlignLeft)
        self.stat_label = QtWidgets.QLabel("等待推流…")
        self.stat_label.setObjectName("monoHint")
        self.stat_label.setWordWrap(True)
        ml.addWidget(self.stat_label)
        self.elapsed_label = QtWidgets.QLabel("推流时长：00:00")
        ml.addWidget(self.elapsed_label)
        top.addWidget(meter, 5)
        lay.addLayout(top)

        rec_card = card("录音控制")
        rl = rec_card.body
        self.rec_btn = QtWidgets.QPushButton("开始录音")
        self.rec_btn.setProperty("primary", True)
        self.rec_btn.clicked.connect(self._toggle_recording)
        rl.addWidget(self.rec_btn)
        self.rec_status = QtWidgets.QLabel("未推流 · 16kHz / 16-bit / mono WAV，自动命名 zhiban_mic_时间戳.wav")
        self.rec_status.setObjectName("hint")
        self.rec_status.setWordWrap(True)
        rl.addWidget(self.rec_status, 1)
        lay.addWidget(rec_card)

        lib_card = card("录音列表")
        ll = lib_card.body
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["文件名", "时长", "大小", "修改时间"])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(168)
        ll.addWidget(self.table)
        btn_row = QtWidgets.QHBoxLayout()
        for text, fn in (("播放试听", self._play_selected),
                         ("停止试听", self._stop_play),
                         ("打开所在文件夹", self._open_folder),
                         ("刷新列表", self._refresh_list),
                         ("删除", self._delete_selected)):
            b = QtWidgets.QPushButton(text)
            if text == "删除":
                b.setProperty("danger", True)
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        ll.addLayout(btn_row)
        lay.addWidget(lib_card)

        self.log_toggle = QtWidgets.QCheckBox("显示 bridge 原始日志（最近 200 行）")
        lay.addWidget(self.log_toggle)
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(140)
        self.log_view.hide()
        lay.addWidget(self.log_view)
        self.log_toggle.toggled.connect(self.log_view.setVisible)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

        ctx.signals.mic_state.connect(self._on_mic_state)
        ctx.signals.mic_log.connect(self._on_mic_log)
        self._on_mic_state(ctx.mic_state)
        self._refresh_list()

    def set_visible_page(self, visible: bool) -> None:
        pass

    def _set_dir(self, path: Path) -> None:
        self.recordings_dir = Path(path)
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.dir_label.setText(str(self.recordings_dir))
        self._refresh_list()

    def _choose_dir(self) -> None:
        chosen = QtWidgets.QFileDialog.getExistingDirectory(self, "选择录音保存目录", str(self.recordings_dir))
        if chosen:
            self._set_dir(Path(chosen))

    def _toggle_stream(self) -> None:
        if self.ctx.mic.state.running:
            msg = self.ctx.mic.stop()
            self.ctx.signals.message.emit(msg)
        else:
            ok, msg = self.ctx.mic.start(
                mock=self.mock_cb.isChecked(),
                virtual_mic=not self.rec_only_cb.isChecked(),
                virtual_mic_device=self.device_combo.currentData() or "CABLE Input",
                port=19877 if self.mock_cb.isChecked() else 19876,
            )
            self.ctx.signals.message.emit(msg)
        self._on_mic_state(self.ctx.mic.state)

    def _toggle_recording(self) -> None:
        if self.ctx.mic.state.recording:
            ok, msg = self.ctx.mic.stop_recording()
        else:
            ok, msg = self.ctx.mic.start_recording(self.recordings_dir)
        self.ctx.signals.message.emit(msg)
        if ok:
            self._refresh_list()

    def _on_mic_state(self, state: MicState) -> None:
        self.start_btn.setText("停止推流 / 停止虚拟麦" if state.running else "开启虚拟麦 / 开始推流")
        self.start_btn.setProperty("primary", not state.running)
        self.start_btn.setProperty("danger", state.running)
        restyle(self.start_btn)
        self.rec_btn.setText("停止录音" if state.recording else "开始录音")
        self.rec_btn.setProperty("recording", state.recording)
        self.rec_btn.setProperty("primary", not state.recording)
        restyle(self.rec_btn)
        self.rec_btn.setEnabled(state.running)
        self.device_combo.setEnabled(not state.running)
        self.mock_cb.setEnabled(not state.running)
        self.rec_only_cb.setEnabled(not state.running)
        if state.running:
            self.wake_pill.setText("唤醒词：已暂停（推断）")
            self.wake_pill.setObjectName("pill_warn")
            self.rec_status.setText(f"推流中（{'模拟' if state.mock else '真机'}）；可随时开始/停止录音，不会中断虚拟麦")
            self.rms_bar.setValue(max(-60, min(0, int(state.rms_db))))
            self.rms_text.setText(f"{state.rms_db:.1f} dBFS")
            self.peak_label.setText(f"RMS {state.rms_db:.1f} · Peak {state.peak_db:.1f} dBFS")
            self.clip_pill.setText("削波：警告" if state.clipping else "削波：无")
            self.clip_pill.setObjectName("pill_bad" if state.clipping else "pill")
            s = state.stats or {}
            self.stat_label.setText(
                f"fps={s.get('fps', 0):.1f}  frames={s.get('frames', 0)}  drop={s.get('drop', 0)}\n"
                f"pcm_bytes={s.get('pcm_bytes', state.pcm_bytes)}  resyncs={s.get('resyncs', 0)}  "
                f"bad_headers={s.get('bad_headers', 0)}  reconnects={s.get('reconnects', 0)}  "
                f"underflows={s.get('underflows', 0)}"
            )
        else:
            self.wake_pill.setText("唤醒词：已恢复（推断）")
            self.wake_pill.setObjectName("pill_ok")
            self.rec_status.setText("未推流 · 16kHz / 16-bit / mono WAV，自动命名 zhiban_mic_时间戳.wav")
            self.rms_bar.setValue(-60)
            self.rms_text.setText("-120.0 dBFS")
            self.peak_label.setText("待机中 · 推流后显示电平")
            self.clip_pill.setText("削波：无")
            self.clip_pill.setObjectName("pill")
            self.stat_label.setText("等待推流…")
        restyle(self.wake_pill)
        restyle(self.clip_pill)

    def _on_mic_log(self, line: str) -> None:
        self.log_view.appendPlainText(redact(line))

    def _tick(self) -> None:
        state = self.ctx.mic.state
        if state.running:
            sec = int(max(0, time.time() - state.started_at))
            self.elapsed_label.setText(f"推流时长：{sec // 60:02d}:{sec % 60:02d}")
            if state.recording:
                self.rec_status.setText(f"录音中… {state.wav_frames / 16000:.1f}s → {Path(state.wav_path).name}")
        else:
            self.elapsed_label.setText("推流时长：00:00")

    def _refresh_list(self) -> None:
        items = list_recordings(self.recordings_dir)
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            for col, value in enumerate((item.name, f"{item.duration_sec:.2f}s",
                                         f"{item.size_bytes / 1024:.1f} KB", item.modified)):
                self.table.setItem(row, col, QtWidgets.QTableWidgetItem(value))

    def _selected_path(self) -> Path | None:
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            return None
        name = self.table.item(row, 0).text()
        return self.recordings_dir / name

    def _play_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        ok, msg = self.ctx.player.play(path)
        self.ctx.signals.message.emit(msg)

    def _stop_play(self) -> None:
        self.ctx.player.stop()
        self.ctx.signals.message.emit("已停止试听")

    def _open_folder(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.recordings_dir)))

    def _delete_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        reply = QtWidgets.QMessageBox.question(
            self, "删除录音", f"确认删除 {path.name}？此操作不可恢复。",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if reply == QtWidgets.QMessageBox.Yes:
            ok, msg = delete_recording(path, self.recordings_dir)
            self.ctx.signals.message.emit(msg)
            self._refresh_list()

    def shutdown(self) -> None:
        self.timer.stop()
