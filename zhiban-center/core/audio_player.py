"""Recording library scanning and asynchronous local WAV preview playback."""

from __future__ import annotations

import threading
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import RECORDINGS_DIR


@dataclass
class RecordingInfo:
    name: str
    path: str
    size_bytes: int
    duration_sec: float
    modified: str
    channels: int = 1
    sample_rate: int = 16000


def list_recordings(directory: Path | str = RECORDINGS_DIR) -> list[RecordingInfo]:
    folder = Path(directory)
    if not folder.is_dir():
        return []
    items: list[RecordingInfo] = []
    for path in sorted(folder.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            with wave.open(str(path), "rb") as wav:
                frames = wav.getnframes()
                rate = wav.getframerate()
                duration = frames / rate if rate else 0.0
                channels = wav.getnchannels()
                sample_rate = rate
        except Exception:
            duration, channels, sample_rate = 0.0, 0, 0
        stat = path.stat()
        items.append(RecordingInfo(
            name=path.name,
            path=str(path),
            size_bytes=stat.st_size,
            duration_sec=duration,
            modified=datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            channels=channels,
            sample_rate=sample_rate,
        ))
    return items


class AudioPlayer:
    """Simple non-blocking sounddevice WAV playback to the default speaker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._playing: str | None = None

    @property
    def playing(self) -> str | None:
        return self._playing

    def play(self, path: Path | str, on_finished=None) -> tuple[bool, str]:
        import numpy as np
        import sounddevice as sd

        wav_path = Path(path)
        if not wav_path.is_file():
            return False, "录音文件不存在"
        try:
            with wave.open(str(wav_path), "rb") as wav:
                raw = wav.readframes(wav.getnframes())
                channels = wav.getnchannels()
                rate = wav.getframerate()
                width = wav.getsampwidth()
            if width != 2:
                return False, "仅支持 16-bit PCM WAV 试听"
            data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            if channels > 1:
                data = data.reshape(-1, channels)
            self.stop()
            with self._lock:
                self._playing = wav_path.name
            sd.play(data, samplerate=rate, blocking=False)
            threading.Thread(target=self._wait_done, args=(wav_path.name, on_finished), daemon=True).start()
            return True, f"试听中：{wav_path.name}"
        except Exception as exc:
            return False, f"播放失败: {exc}"

    def _wait_done(self, name: str, on_finished=None) -> None:
        import sounddevice as sd

        sd.wait()
        with self._lock:
            if self._playing == name:
                self._playing = None
        if on_finished is not None:
            try:
                on_finished()
            except Exception:
                pass

    def stop(self) -> None:
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        with self._lock:
            self._playing = None


def delete_recording(path: Path | str, recordings_dir: Path | str = RECORDINGS_DIR) -> tuple[bool, str]:
    target = Path(path).resolve()
    root = Path(recordings_dir).resolve()
    if root not in target.parents or target.suffix.lower() != ".wav":
        return False, "只能删除录音目录内的 .wav 文件"
    try:
        target.unlink()
        return True, f"已删除 {target.name}"
    except Exception as exc:
        return False, f"删除失败: {exc}"
