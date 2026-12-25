"""Lifecycle management for pc_mic_bridge.py with raw PCM level metering and WAV recording."""

from __future__ import annotations

import math
import re
import subprocess
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .config import ADB_EXE, BRIDGE_SCRIPT, LOGS_DIR, PYTHON_EXE, RECORDINGS_DIR, redact
from .local_services import find_bridge_processes

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
PCM_CHUNK_BYTES = 640  # 320 samples @ 16 kHz, 16-bit mono = 20 ms
SAMPLE_RATE = 16000
LOG_MAX_BYTES = 5 * 1024 * 1024

STAT_RE = re.compile(
    r"\[stat\]\s+fps=([\d.]+)\s+frames=(\d+)\s+drop=(\d+)\s+pcm_bytes=(\d+)\s+"
    r"resyncs=(\d+)\s+bad_headers=(\d+)\s+reconnects=(\d+)"
)
UNDERFLOW_RE = re.compile(r"\[virtual-mic\]\s+underflow\s+#(\d+)")
DONE_RE = re.compile(r"\[done\]\s+frames=(\d+)\s+drop=(\d+)\s+pcm_bytes=(\d+)")


def parse_stderr_line(line: str, stats: dict[str, Any]) -> str | None:
    """Update stats dict from a bridge stderr line; return an event name if matched."""
    m = STAT_RE.search(line)
    if m:
        stats.update({
            "fps": float(m.group(1)),
            "frames": int(m.group(2)),
            "drop": int(m.group(3)),
            "pcm_bytes": int(m.group(4)),
            "resyncs": int(m.group(5)),
            "bad_headers": int(m.group(6)),
            "reconnects": int(m.group(7)),
        })
        return "stat"
    m = UNDERFLOW_RE.search(line)
    if m:
        stats["underflows"] = int(m.group(1))
        return "underflow"
    m = DONE_RE.search(line)
    if m:
        stats.update({"frames": int(m.group(1)), "drop": int(m.group(2)), "pcm_bytes": int(m.group(3))})
        return "done"
    if "[error]" in line:
        return "error"
    return None


def compute_pcm_levels(pcm: bytes) -> tuple[float, float, bool]:
    """Return (rms_dbfs, peak_dbfs, clipping) for raw 16-bit mono PCM."""
    import numpy as np

    if len(pcm) < 2:
        return -120.0, -120.0, False
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
    if samples.size == 0:
        return -120.0, -120.0, False
    peak = float(np.max(np.abs(samples))) / 32768.0
    rms = float(np.sqrt(np.mean(samples * samples))) / 32768.0
    rms_db = 20.0 * math.log10(max(rms, 1e-6))
    peak_db = 20.0 * math.log10(max(peak, 1e-6))
    return rms_db, peak_db, peak >= 0.999


def _read_exact(stream, size: int) -> bytes:
    """Read up to `size` bytes, tolerating short reads on a pipe."""
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


@dataclass
class MicState:
    running: bool = False
    mock: bool = False
    virtual_mic: bool = False
    recording: bool = False
    started_at: float = 0.0
    wav_path: str = ""
    wav_frames: int = 0
    rms_db: float = -120.0
    peak_db: float = -120.0
    clipping: bool = False
    pcm_bytes: int = 0
    stats: dict[str, Any] = field(default_factory=dict)


class MicManager:
    """Owns the pc_mic_bridge.py subprocess and drains its stdout continuously."""

    def __init__(
        self,
        on_state: Callable[[MicState], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        recordings_dir: Path | str = RECORDINGS_DIR,
    ) -> None:
        self.on_state = on_state
        self.on_log = on_log
        self.recordings_dir = Path(recordings_dir)
        self.state = MicState()
        self._proc: subprocess.Popen | None = None
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._watch_thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._wav: wave.Wave_write | None = None
        self._logs: deque[str] = deque(maxlen=200)
        self._last_emit = 0.0

    def _emit_state(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit < 0.05:
            return
        self._last_emit = now
        if self.on_state is not None:
            try:
                self.on_state(self._snapshot())
            except Exception:
                pass

    def _snapshot(self) -> MicState:
        with self._lock:
            return MicState(
                running=self.state.running,
                mock=self.state.mock,
                virtual_mic=self.state.virtual_mic,
                recording=self.state.recording,
                started_at=self.state.started_at,
                wav_path=self.state.wav_path,
                wav_frames=self.state.wav_frames,
                rms_db=self.state.rms_db,
                peak_db=self.state.peak_db,
                clipping=self.state.clipping,
                pcm_bytes=self.state.pcm_bytes,
                stats=dict(self.state.stats),
            )

    def _append_log(self, line: str) -> None:
        clean = redact(line.rstrip())
        if not clean:
            return
        with self._lock:
            self._logs.append(clean)
        try:
            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            log_path = LOGS_DIR / "mic_bridge.log"
            if log_path.exists() and log_path.stat().st_size > LOG_MAX_BYTES:
                log_path.replace(log_path.with_suffix(".log.1"))
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"[{datetime.now().strftime('%H:%M:%S')}] {clean}\n")
        except OSError:
            pass
        if self.on_log is not None:
            try:
                self.on_log(clean)
            except Exception:
                pass

    def recent_logs(self, limit: int = 200) -> list[str]:
        with self._lock:
            return list(self._logs)[-limit:]

    def _close_wav(self) -> None:
        with self._lock:
            if self._wav is not None:
                try:
                    self._wav.close()
                except Exception as exc:
                    self._append_log(f"[warn] WAV finalize failed: {exc}")
                self._wav = None
            self.state.recording = False

    def build_args(
        self,
        mock: bool = False,
        virtual_mic: bool = True,
        virtual_mic_device: str = "CABLE Input",
        port: int = 19876,
        duration: float = 0.0,
    ) -> list[str]:
        args = [str(PYTHON_EXE), "-u", str(BRIDGE_SCRIPT)]
        if mock:
            args += ["--mock", "--transport", "tcp", "--port", str(port)]
        else:
            args += [
                "--transport", "adb-hexdump",
                "--adb-path", str(ADB_EXE),
                "--port", str(port),
            ]
        args += ["--stdout-raw"]
        if virtual_mic:
            args += ["--virtual-mic", "--virtual-mic-device", virtual_mic_device]
        if duration > 0:
            args += ["--duration", str(duration)]
        return args

    def start(
        self,
        mock: bool = False,
        virtual_mic: bool = True,
        virtual_mic_device: str = "CABLE Input",
        port: int = 19876,
        duration: float = 0.0,
    ) -> tuple[bool, str]:
        """Start the bridge; returns (ok, message)."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return False, "推流已在运行中"
            existing = find_bridge_processes()
            if existing:
                return False, f"检测到已有 pc_mic_bridge.py 进程（PID {existing[0].get('ProcessId')}），请先停止后再开启"
            args = self.build_args(mock, virtual_mic, virtual_mic_device, port, duration)
            try:
                self._proc = subprocess.Popen(
                    args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                return False, f"启动失败: {exc}"

            self.state = MicState(
                running=True,
                mock=mock,
                virtual_mic=virtual_mic,
                started_at=time.time(),
                stats={"fps": 0.0, "frames": 0, "drop": 0, "pcm_bytes": 0,
                       "resyncs": 0, "bad_headers": 0, "reconnects": 0, "underflows": 0},
            )
            self._logs.clear()
        self._append_log(f"[gui] start {'MOCK' if mock else 'DEVICE'} pid={self._proc.pid}")
        self._stdout_thread = threading.Thread(target=self._stdout_loop, name="zc-mic-stdout", daemon=True)
        self._stderr_thread = threading.Thread(target=self._stderr_loop, name="zc-mic-stderr", daemon=True)
        self._watch_thread = threading.Thread(target=self._watch_loop, name="zc-mic-watch", daemon=True)
        for th in (self._stdout_thread, self._stderr_thread, self._watch_thread):
            th.start()
        self._emit_state(force=True)
        return True, f"已启动（PID {self._proc.pid}）"

    def _stdout_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        last_db_emit = 0.0
        try:
            while True:
                chunk = _read_exact(proc.stdout, PCM_CHUNK_BYTES)
                if not chunk:
                    break
                rms_db, peak_db, clipping = compute_pcm_levels(chunk)
                with self._lock:
                    self.state.rms_db = rms_db
                    self.state.peak_db = peak_db
                    self.state.clipping = clipping
                    self.state.pcm_bytes += len(chunk)
                    if self.state.recording and self._wav is not None:
                        self._wav.writeframesraw(chunk)
                        self.state.wav_frames += len(chunk) // 2
                        if self.state.wav_frames % 1600 < 320:  # flush ~every 100 ms
                            self._wav._file.flush()
                now = time.monotonic()
                if now - last_db_emit >= 0.05:
                    last_db_emit = now
                    self._emit_state(force=True)
        except Exception as exc:
            self._append_log(f"[error] stdout reader: {exc}")
        finally:
            self._close_wav()
            self._emit_state(force=True)

    def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                self._append_log(line)
                with self._lock:
                    event = parse_stderr_line(line, self.state.stats)
                if event in ("stat", "underflow", "done", "error"):
                    self._emit_state(force=True)
        except Exception as exc:
            self._append_log(f"[error] stderr reader: {exc}")

    def _watch_loop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        rc = proc.wait()
        self._close_wav()
        self._append_log(f"[gui] bridge exited rc={rc}")
        with self._lock:
            self.state.running = False
            self._proc = None
        self._emit_state(force=True)

    def start_recording(self, output_dir: Path | str | None = None) -> tuple[bool, str]:
        with self._lock:
            if not self.state.running:
                return False, "请先开启推流"
            if self.state.recording:
                return False, "正在录音中"
            target_dir = Path(output_dir or self.recordings_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            filename = f"zhiban_mic_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"
            wav_path = target_dir / filename
            try:
                self._wav = wave.open(str(wav_path), "wb")
                self._wav.setnchannels(1)
                self._wav.setsampwidth(2)
                self._wav.setframerate(SAMPLE_RATE)
                self._wav._file.flush()  # RIFF header is on disk from the start
                self.state.wav_path = str(wav_path)
                self.state.wav_frames = 0
                self.state.recording = True
            except Exception as exc:
                return False, f"无法创建 WAV: {exc}"
        self._append_log(f"[gui] recording -> {wav_path}")
        self._emit_state(force=True)
        return True, str(wav_path)

    def stop_recording(self) -> tuple[bool, str]:
        with self._lock:
            if not self.state.recording:
                return False, "当前未在录音"
        self._close_wav()
        path = self.state.wav_path
        frames = self.state.wav_frames
        self._append_log(f"[gui] recording saved frames={frames} path={path}")
        self._emit_state(force=True)
        return True, f"已保存 {frames / SAMPLE_RATE:.2f}s → {Path(path).name}"

    def stop(self) -> str:
        """Stop the bridge and guarantee no orphan adb/nc child processes remain."""
        self._close_wav()
        with self._lock:
            proc = self._proc
            self._proc = None
            self.state.running = False
        if proc is None:
            self._kill_orphan_adb()
            return "推流未运行"
        pid = proc.pid
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        # pc_mic_bridge.py spawns adb.exe as a child; terminating python alone
        # leaves `adb shell nc 127.0.0.1 19876 | hexdump` holding the mic_tee slot.
        # Always kill the whole process tree, not just on timeout.
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
            self._append_log(f"[gui] taskkill /T /F /PID {pid}")
        except Exception as exc:
            self._append_log(f"[warn] taskkill failed: {exc}")
        for th in (self._stdout_thread, self._stderr_thread, self._watch_thread):
            if th is not None and th.is_alive():
                th.join(timeout=2.0)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        self._kill_orphan_adb()
        self._emit_state(force=True)
        return f"已停止推流（PID {pid}）"

    @staticmethod
    def _kill_orphan_adb() -> None:
        """Kill any remaining adb.exe process holding the 19876 mic_tee connection."""
        for item in find_bridge_processes():
            if str(item.get("Name", "")).lower().startswith("adb") and "19876" in str(item.get("CommandLine", "")):
                orphan_pid = item.get("ProcessId")
                if orphan_pid:
                    try:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(orphan_pid)],
                                       capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
                    except Exception:
                        pass
