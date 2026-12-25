"""Offline unit tests for mic bridge stderr parsing and --mock PCM/WAV pipeline."""

from __future__ import annotations

import math
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.mic_manager import MicManager, compute_pcm_levels, parse_stderr_line
from core.audio_player import delete_recording, list_recordings


class ParserTests(unittest.TestCase):
    def test_parse_stat_line(self):
        stats = {}
        line = "[stat] fps=50.0 frames=100 drop=2 pcm_bytes=64000 resyncs=1 bad_headers=0 reconnects=0"
        self.assertEqual(parse_stderr_line(line, stats), "stat")
        self.assertEqual(stats["fps"], 50.0)
        self.assertEqual(stats["pcm_bytes"], 64000)
        self.assertEqual(stats["resyncs"], 1)

    def test_parse_underflow_and_error(self):
        stats = {}
        self.assertEqual(parse_stderr_line("[virtual-mic] underflow #7", stats), "underflow")
        self.assertEqual(stats["underflows"], 7)
        self.assertEqual(parse_stderr_line("[error] adb failed", stats), "error")
        self.assertIsNone(parse_stderr_line("[mock] local generator", stats))

    def test_compute_pcm_levels_440hz(self):
        t = np.arange(1600) / 16000.0
        pcm = (0.5 * np.sin(2 * math.pi * 440 * t) * 32767).astype("<i2").tobytes()
        rms, peak, clip = compute_pcm_levels(pcm)
        self.assertAlmostEqual(rms, -9.03, delta=0.3)
        self.assertAlmostEqual(peak, -6.02, delta=0.3)
        self.assertFalse(clip)
        self.assertEqual(compute_pcm_levels(b"")[:2], (-120.0, -120.0))


class MockBridgeTests(unittest.TestCase):
    def test_mock_stdout_raw_rms_and_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = MicManager(recordings_dir=tmp)
            ok, msg = manager.start(mock=True, virtual_mic=False, duration=4.0, port=19877)
            self.assertTrue(ok, msg)
            try:
                ok2, path = manager.start_recording()
                self.assertTrue(ok2, path)
                deadline = time.monotonic() + 10.0
                while manager.state.pcm_bytes < 48000 and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertGreater(manager.state.pcm_bytes, 10000)
                self.assertGreater(manager.state.rms_db, -80.0)
                ok3, saved = manager.stop_recording()
                self.assertTrue(ok3, saved)
                manager.stop()
                deadline2 = time.monotonic() + 5.0
                while (manager._stdout_thread is not None and manager._stdout_thread.is_alive()
                       and time.monotonic() < deadline2):
                    time.sleep(0.05)
                with wave.open(path, "rb") as wav:
                    self.assertEqual(wav.getnchannels(), 1)
                    self.assertEqual(wav.getsampwidth(), 2)
                    self.assertEqual(wav.getframerate(), 16000)
                    frames = wav.getnframes()
                    raw = wav.readframes(frames)
                self.assertGreater(frames, 16000)
                audio = np.frombuffer(raw, dtype="<i2").astype(np.float64)
                spectrum = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
                freqs = np.fft.rfftfreq(len(audio), 1.0 / 16000.0)
                self.assertAlmostEqual(float(freqs[int(np.argmax(spectrum))]), 440.0, delta=5.0)
                items = list_recordings(tmp)
                self.assertEqual(len(items), 1)
                self.assertGreater(items[0].duration_sec, 1.0)
                ok4, _ = delete_recording(path, recordings_dir=tmp)
                self.assertTrue(ok4)
                self.assertEqual(list_recordings(tmp), [])
            finally:
                manager.stop()


if __name__ == "__main__":
    unittest.main()
