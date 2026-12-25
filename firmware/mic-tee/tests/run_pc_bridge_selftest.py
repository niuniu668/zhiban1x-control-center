#!/usr/bin/env python3
"""Offline self-test evidence for pc_mic_bridge.py (no adb/device access)."""

import importlib.util
import math
import os
import struct
import subprocess
import sys
import tempfile
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BRIDGE = os.environ.get("ZMIC_BRIDGE_PATH") or os.path.join(ROOT, "robot-mic", "pc_mic_bridge.py")


def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return p.returncode, p.stdout, p.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="zmic_bridge_test_")
    wav = os.path.join(tmp, "smoke_440hz.wav")
    lines = []
    lines.append("CMD: python pc_mic_bridge.py --loopback-smoke --duration 3.0 --port 19877 --wav <tmp>/smoke_440hz.wav")
    rc, out, err = run([sys.executable, BRIDGE, "--loopback-smoke", "--duration", "3.0",
                        "--port", "19877", "--wav", wav])
    lines.append(err.strip())
    lines.append(f"rc={rc}")
    assert rc == 0

    with wave.open(wav, "rb") as w:
        rate, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        pcm = w.readframes(n)
    data = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    spec = np.abs(np.fft.rfft(data * np.hanning(len(data))))
    freqs = np.fft.rfftfreq(len(data), 1.0 / rate)
    peak = freqs[int(np.argmax(spec))]
    lines.append(f"WAV: rate={rate} ch={ch} bits={sw * 8} frames={n} duration={n / rate:.3f}s")
    lines.append(f"FFT: peak={peak:.3f}Hz err={abs(peak - 440.0):.3f}Hz ZMIC_in_pcm={b'ZMIC' in pcm}")
    assert rate == 16000 and ch == 1 and sw == 2
    assert abs(peak - 440.0) < 5.0 and b"ZMIC" not in pcm

    spec_mod = importlib.util.spec_from_file_location("pc_mic_bridge", BRIDGE)
    mod = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(mod)
    hdr = struct.pack(mod.ZMIC_HEADER_FMT, mod.ZMIC_MAGIC, 16000, 1, 16, 4)
    stream = (b"GARBAGE" + hdr + b"\x01\x02\x03\x04" +
              b"ZMIC" + struct.pack(mod.ZMIC_HEADER_FMT, b"BAD!", 16000, 1, 16, 4) +
              b"ABCD" + hdr + b"\xaa\xbb\xcc\xdd")
    parser = mod.ZmicParser()
    got = []
    parser.feed(stream, got.append)
    lines.append(f"PARSER_RESYNC: frames={parser.frames} resyncs={parser.resyncs} "
                 f"bad_headers={parser.bad_headers} payloads={got}")
    assert parser.frames == 2 and got == [b"\x01\x02\x03\x04", b"\xaa\xbb\xcc\xdd"]

    # Regression: resync trimming must not unpack a header shorter than 16 bytes.
    hdr16 = struct.pack(mod.ZMIC_HEADER_FMT, mod.ZMIC_MAGIC, 16000, 1, 16, 4)
    parser2 = mod.ZmicParser()
    got2 = []
    parser2.feed(b"0123456789" + hdr16[:6], got2.append)
    parser2.feed(hdr16[6:] + b"\x05\x06\x07\x08", got2.append)
    lines.append(f"PARSER_PARTIAL_HEADER: frames={parser2.frames} payloads={got2}")
    assert got2 == [b"\x05\x06\x07\x08"]

    # Hexdump transport line decoder (BusyBox hexdump -v -C format).
    sample = (b"00000000  5a 4d 49 43 80 3e 00 00  01 00 10 00 04 00 00 00  "
              b"|ZMIC.>..........|\r\r\n")
    dec = mod.parse_hexdump_line(sample)
    lines.append(f"HEXDUMP_DECODE: len={len(dec)} hex={dec.hex()}")
    assert dec == hdr16 and mod.parse_hexdump_line(b"not a hexdump line") is None

    # Virtual-mic resampler: 640 samples @16k (two 20 ms frames) -> ~1918 samples @48k
    # (streaming linear interpolation keeps a constant 2-sample look-ahead delay).
    tone16k = (8000 * np.sin(2 * np.pi * 440.0 * np.arange(640) / 16000.0)).astype("<i2")
    resampler = mod.StreamResampler(16000, 48000)
    out48k = resampler.process(tone16k.tobytes())
    y = np.frombuffer(out48k, dtype="<i2").astype(np.float64)
    fy = np.fft.rfftfreq(len(y), 1 / 48000.0)
    peak_y = float(fy[int(np.argmax(np.abs(np.fft.rfft(y))))])
    lines.append(f"RESAMPLER: in=640@16k out={len(y)}@48k peak={peak_y:.1f}Hz")
    assert abs(len(y) - 1920) <= 3 and abs(peak_y - 440.0) <= 25.0

    # Polyphase FIR resampler (used for the integer 16k -> 48k VB-CABLE path):
    # exact 3x sample count, 440 Hz preserved, passband amplitude preserved.
    tone100ms = (8000 * np.sin(2 * np.pi * 440.0 * np.arange(1600) / 16000.0)).astype("<i2")
    poly = mod.PolyphaseResampler(16000, 48000)
    poly_out = np.frombuffer(poly.process(tone100ms.tobytes()), dtype="<i2").astype(np.float64)
    fpoly = np.fft.rfftfreq(len(poly_out), 1 / 48000.0)
    peak_poly = float(fpoly[int(np.argmax(np.abs(np.fft.rfft(poly_out * np.hanning(len(poly_out))))))])
    rms_poly = float(np.sqrt(np.mean(poly_out * poly_out)))
    lines.append(f"POLYPHASE_RESAMPLER: in=1600@16k out={len(poly_out)}@48k peak={peak_poly:.2f}Hz rms={rms_poly:.2f}")
    assert len(poly_out) == 4800 and abs(peak_poly - 440.0) <= 1.0 and abs(rms_poly - 5656.85) < 30.0

    # VB-CABLE WASAPI requires stereo output; mono PCM must be duplicated to L/R.
    stereo = mod.expand_mono_channels(b"\x01\x00\x02\x00", 2)
    lines.append(f"EXPAND_MONO_TO_STEREO: {stereo.hex()}")
    assert stereo == b"\x01\x00\x01\x00\x02\x00\x02\x00"

    # Virtual-mic device resolution prefers WASAPI when many host APIs expose the same name.
    class FakeSD:
        def query_devices(self, idx=None):
            devs = [
                {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 0,
                 "max_output_channels": 16, "max_input_channels": 0, "default_samplerate": 44100.0},
                {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 1,
                 "max_output_channels": 2, "max_input_channels": 0, "default_samplerate": 48000.0},
            ]
            return devs[idx] if idx is not None else devs

        def query_hostapis(self):
            return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    picked = mod.resolve_sounddevice_device(FakeSD(), "CABLE Input", want_output=True)
    lines.append(f"SD_DEVICE_RESOLVE: picked={picked} hostapi=Windows WASAPI")
    assert picked == 1

    # Missing/unknown virtual-mic device must not block WAV capture.
    wav2 = os.path.join(tmp, "vm_fallback.wav")
    lines.append("CMD: python pc_mic_bridge.py --loopback-smoke --duration 1.0 --port 19880 --virtual-mic --virtual-mic-device ZMIC_NO_SUCH_DEVICE --wav <tmp>/vm_fallback.wav")
    rc2, _, err2 = run([sys.executable, BRIDGE, "--loopback-smoke", "--duration", "1.0",
                        "--port", "19880", "--virtual-mic", "--virtual-mic-device",
                        "ZMIC_NO_SUCH_DEVICE", "--wav", wav2])
    lines.append(err2.strip())
    lines.append(f"rc={rc2}")
    assert rc2 == 0 and "virtual-mic output failed" in err2
    with wave.open(wav2, "rb") as w:
        assert w.getnframes() > 10000

    lines.append("RESULT: ALL PASS (offline, no adb/device access)")
    text = "\n".join(lines) + "\n"
    print(text)
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pc_bridge_selftest.log")
    with open(log, "w", encoding="utf-8") as f:
        f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
