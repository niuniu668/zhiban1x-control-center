#!/usr/bin/env python3
"""GS705B (sair mic_tee) -> PC offline-capable ZMIC receiver bridge.

Only Python 3.12 standard library is used for the core link. Wire protocol v1
(robot-mic/host-prototype/README.md section 2): EVERY 640-byte PCM frame
is preceded by a 16-byte little-endian ZMIC header:

    magic "ZMIC" | u32 sample_rate | u16 channels | u16 bits | u32 payload_bytes

Default output is 16 kHz / 16-bit / mono PCM (WAV, raw stdout pipe and/or
optional sounddevice virtual mic). ``adb forward`` is NEVER executed unless
``--setup-forward`` is explicitly passed. ``--mock`` starts a local 440 Hz
ZMIC generator on 127.0.0.1 and requires neither a device nor adb.
"""

from __future__ import annotations

import argparse
import math
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import wave

ZMIC_MAGIC = b"ZMIC"
ZMIC_HEADER_SIZE = 16
ZMIC_HEADER_FMT = "<4sIHHI"
ZMIC_DEFAULT_RATE = 16000
ZMIC_DEFAULT_CH = 1
ZMIC_DEFAULT_BITS = 16
ZMIC_MAX_PAYLOAD = 2048
ZMIC_FRAME_SAMPLES = 320
ZMIC_FRAME_BYTES = 640
MOCK_DURATION = 3.0
RECONNECT_DELAY = 0.5
RECONNECT_MAX_DELAY = 4.0
HEXDUMP_LINE_RE = re.compile(rb"^[0-9a-fA-F]{8}  ([0-9a-fA-F ]+)  \|")


def parse_hexdump_line(line: bytes) -> bytes | None:
    """Decode one `hexdump -v -C` line back to exact bytes (None if not a data line)."""
    m = HEXDUMP_LINE_RE.match(line.rstrip(b"\r\n"))
    if not m:
        return None
    hexpart = m.group(1).replace(b" ", b"")
    if len(hexpart) % 2 != 0:
        return None
    try:
        return bytes.fromhex(hexpart.decode("ascii"))
    except ValueError:
        return None


def pack_zmic_frame(sample_rate: int, channels: int, bits: int, pcm: bytes) -> bytes:
    """Pack one self-describing ZMIC frame (16B header + PCM payload)."""
    header = struct.pack(
        ZMIC_HEADER_FMT, ZMIC_MAGIC, sample_rate, channels, bits, len(pcm)
    )
    return header + pcm


class ZmicParser:
    """Incremental frame parser with magic resynchronization and size validation.

    Statistics:
      frames      - valid complete PCM frames emitted
      bytes       - PCM payload bytes emitted
      drop        - rejected/corrupted frame or resync events
      resyncs     - discarded bytes while searching for the next "ZMIC" magic
      bad_headers - frames rejected after a "ZMIC" magic (bad rate/ch/bits/len)
    """

    def __init__(self) -> None:
        self.buf = bytearray()
        self.frames = 0
        self.bytes = 0
        self.drop = 0
        self.resyncs = 0
        self.bad_headers = 0

    def feed(self, data: bytes, emit) -> None:
        self.buf.extend(data)
        buf = self.buf
        while len(buf) >= ZMIC_HEADER_SIZE:
            idx = buf.find(ZMIC_MAGIC)
            if idx < 0:
                self.resyncs += 1
                self.drop += 1
                del buf[: max(0, len(buf) - 3)]
                return
            if idx > 0:
                self.resyncs += idx
                self.drop += 1
                del buf[:idx]
                if len(buf) < ZMIC_HEADER_SIZE:
                    return
            magic, rate, ch, bits, plen = struct.unpack_from(
                ZMIC_HEADER_FMT, buf, 0
            )
            if (
                magic != ZMIC_MAGIC
                or rate != ZMIC_DEFAULT_RATE
                or ch != ZMIC_DEFAULT_CH
                or bits != ZMIC_DEFAULT_BITS
                or plen == 0
                or plen > ZMIC_MAX_PAYLOAD
            ):
                self.bad_headers += 1
                self.drop += 1
                del buf[:1]
                continue
            total = ZMIC_HEADER_SIZE + plen
            if len(buf) < total:
                return
            pcm = bytes(buf[ZMIC_HEADER_SIZE:total])
            del buf[:total]
            self.frames += 1
            self.bytes += len(pcm)
            emit(pcm)

    def finalize(self) -> None:
        """Account for an incomplete trailing frame when a connection ends."""
        if self.buf:
            self.drop += 1
            self.buf.clear()


class StreamResampler:
    """Stateful 16-bit mono linear resampler (default 16 kHz -> 48 kHz for VB-CABLE)."""

    def __init__(self, in_rate: int = ZMIC_DEFAULT_RATE, out_rate: int = 48000) -> None:
        if in_rate <= 0 or out_rate <= 0:
            raise ValueError("sample rates must be positive")
        self.in_rate = in_rate
        self.out_rate = out_rate
        self.step = in_rate / float(out_rate)
        self.next_t = 0.0
        self.prev = 0
        self.count = 0

    def process(self, pcm: bytes) -> bytes:
        n = len(pcm) // 2
        if n <= 0:
            return b""
        samples = struct.unpack("<%dh" % n, pcm[: n * 2])
        out = []
        for cur in samples:
            if self.count == 0:
                if self.next_t <= 0.0:
                    out.append(cur)
                    self.next_t += self.step
                self.prev = cur
                self.count = 1
                continue
            k = self.count
            while self.next_t <= k and self.next_t > (k - 1):
                alpha = self.next_t - (k - 1)
                val = int(round(self.prev + (cur - self.prev) * alpha))
                if val > 32767:
                    val = 32767
                elif val < -32768:
                    val = -32768
                out.append(val)
                self.next_t += self.step
            self.prev = cur
            self.count += 1
        return struct.pack("<%dh" % len(out), *out)


class PolyphaseResampler:
    """Exact integer-ratio 16-bit mono FIR upsampler (default 1:3 -> 48 kHz).

    A Blackman-windowed sinc prototype is split into ``factor`` polyphase
    branches.  It produces exactly ``factor`` output samples per input
    sample, so a 320-sample ZMIC frame always becomes 960 samples at 48 kHz
    (no floating-point phase drift), and images above the 8 kHz input Nyquist
    are suppressed by the FIR low-pass.
    """

    def __init__(
        self,
        in_rate: int = ZMIC_DEFAULT_RATE,
        out_rate: int = 48000,
        taps_per_phase: int = 16,
    ) -> None:
        if in_rate <= 0 or out_rate <= 0 or out_rate % in_rate != 0:
            raise ValueError("PolyphaseResampler requires an integer output/input rate ratio")
        self.in_rate = in_rate
        self.out_rate = out_rate
        self.factor = out_rate // in_rate
        self.taps = taps_per_phase
        total = self.factor * taps_per_phase
        center = (total - 1) / 2.0
        proto = []
        for m in range(total):
            x = (m - center) / float(self.factor)
            sinc = 1.0 if abs(x) < 1e-12 else math.sin(math.pi * x) / (math.pi * x)
            w = (
                0.42
                - 0.5 * math.cos(2.0 * math.pi * m / (total - 1))
                + 0.08 * math.cos(4.0 * math.pi * m / (total - 1))
            )
            proto.append(sinc * w)
        self.phases = []
        for p in range(self.factor):
            g = [proto[p + self.factor * j] for j in range(taps_per_phase)]
            s = sum(g)
            self.phases.append([v / s for v in g])
        self.history = [0] * taps_per_phase

    def process(self, pcm: bytes) -> bytes:
        n = len(pcm) // 2
        if n <= 0:
            return b""
        samples = struct.unpack("<%dh" % n, pcm[: n * 2])
        k = self.taps
        phases = self.phases
        hist = self.history
        out = []
        for cur in samples:
            for g in phases:
                acc = g[0] * cur
                for j in range(1, k):
                    acc += g[j] * hist[j - 1]
                val = int(round(acc))
                if val > 32767:
                    val = 32767
                elif val < -32768:
                    val = -32768
                out.append(val)
            hist = [cur] + hist[:-1]
        self.history = hist
        return struct.pack("<%dh" % len(out), *out)


def resolve_sounddevice_device(sd, spec: str, want_output: bool = True) -> int:
    """Resolve a name substring or numeric index to one sounddevice index.

    Many Windows hosts expose the same VB-CABLE endpoint through MME,
    DirectSound, WASAPI and WDM-KS.  sounddevice's own name lookup rejects
    ambiguous names, so prefer the WASAPI endpoint explicitly.
    """
    text = str(spec).strip()
    want_key = "max_output_channels" if want_output else "max_input_channels"
    if text.isdigit():
        idx = int(text)
        info = sd.query_devices(idx)
        if info.get(want_key, 0) <= 0:
            raise ValueError(f"device index {idx} has no {'output' if want_output else 'input'} channels")
        return idx
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    needle = text.lower()
    matches = [
        i
        for i, d in enumerate(devices)
        if needle in str(d.get("name", "")).lower() and d.get(want_key, 0) > 0
    ]
    if not matches:
        raise ValueError(f"no {'output' if want_output else 'input'} device matching '{spec}'")
    for i in matches:
        api = str(hostapis[devices[i]["hostapi"]].get("name", "")).lower()
        if "wasapi" in api:
            return i
    return matches[0]


def expand_mono_channels(pcm: bytes, channels: int) -> bytes:
    """Duplicate 16-bit mono PCM to the requested channel count (e.g. 2 = L/R stereo)."""
    if channels <= 1:
        return pcm
    n = len(pcm) // 2
    if n <= 0:
        return b""
    samples = struct.unpack("<%dh" % n, pcm[: n * 2])
    out = []
    for s in samples:
        out.extend([s] * channels)
    return struct.pack("<%dh" % len(out), *out)


class VirtualMicSink:
    """Jitter-buffered writer for a sounddevice RawOutputStream.

    ``write`` only enqueues resampled/stereo PCM; a dedicated thread keeps
    the audio device fed (with 100 ms prebuffer) so adb hexdump bursts and
    Python scheduling jitter do not cause WASAPI underruns.
    """

    def __init__(
        self,
        sd,
        device_idx: int,
        samplerate: int,
        channels: int,
        prebuffer_ms: int = 150,
    ) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self.prebuffer_ms = prebuffer_ms
        self.frame_bytes = channels * 2
        self.stream = sd.RawOutputStream(
            samplerate=samplerate,
            channels=channels,
            dtype="int16",
            device=device_idx,
        )
        self.prebuffer_bytes = max(1, int(samplerate * prebuffer_ms / 1000.0)) * self.frame_bytes
        self.silence_chunk = b"\x00" * (int(samplerate * 0.02) * self.frame_bytes)
        self.queue: "queue.Queue[bytes]" = queue.Queue(maxsize=1000)
        self.prebuf = bytearray()
        self.stop_event = threading.Event()
        self.underflows = 0
        self.underflow_times = []
        self.overflow_bytes = 0
        self._data_seen = False
        self._t0 = time.monotonic()
        self.stream.start()
        self.thread = threading.Thread(target=self._run, name="vmic-writer", daemon=True)
        self.thread.start()

    def write(self, data: bytes) -> None:
        if self.stop_event.is_set() or not data:
            return
        if len(self.prebuf) < self.prebuffer_bytes:
            self.prebuf.extend(data)
            if len(self.prebuf) >= self.prebuffer_bytes:
                self.queue.put(bytes(self.prebuf))
                self.prebuf.clear()
                self._data_seen = True
            return
        try:
            self.queue.put_nowait(data)
        except queue.Full:
            self.overflow_bytes += len(data)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            try:
                data = self.queue.get(timeout=0.02)
            except queue.Empty:
                if self._data_seen:
                    self.underflows += 1
                    elapsed = round(time.monotonic() - self._t0, 3)
                    self.underflow_times.append(elapsed)
                    if len(self.underflow_times) <= 10:
                        print(
                            f"[virtual-mic] underflow #{self.underflows} at +{elapsed:.3f}s",
                            file=sys.stderr,
                        )
                try:
                    self.stream.write(self.silence_chunk)
                except Exception:
                    break
                continue
            try:
                self.stream.write(data)
            except Exception:
                break

    def close(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=2.0)
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


class SinkSet:
    """Output sinks: WAV file, raw PCM stdout, optional sounddevice virtual mic."""

    def __init__(
        self,
        wav_path: str | None = None,
        stdout_raw: bool = False,
        virtual_mic: bool = False,
        virtual_mic_device: str = "CABLE Input",
    ) -> None:
        self.wav = None
        self.wav_file = None
        self.wav_path = wav_path
        self.stdout_raw = stdout_raw
        self.sounddevice = None
        self.vmic = None
        self.resampler = None
        self.out_samplerate = 0
        self.out_channels = 0
        self.since_flush = 0
        self.enabled = False

        if wav_path:
            self.wav_file = open(wav_path, "wb")
            self.wav = wave.open(self.wav_file, "wb")
            self.wav.setnchannels(ZMIC_DEFAULT_CH)
            self.wav.setsampwidth(ZMIC_DEFAULT_BITS // 8)
            self.wav.setframerate(ZMIC_DEFAULT_RATE)
            self.enabled = True

        if stdout_raw:
            self.enabled = True

        if virtual_mic:
            try:
                import sounddevice as sd
            except ImportError:
                print(
                    "[error] --virtual-mic requires sounddevice (not installed).\n"
                    "        Install VB-Audio Virtual Cable first, then:\n"
                    "          pip install sounddevice\n"
                    "        Set the system default recording device to "
                    "'CABLE Output' and the output device to 'CABLE Input'.\n"
                    "        WAV / --stdout-raw remain available without it.",
                    file=sys.stderr,
                )
                sd = None
            if sd is not None:
                try:
                    self.sounddevice = sd
                    dev_idx = resolve_sounddevice_device(sd, virtual_mic_device, want_output=True)
                    info = sd.query_devices(dev_idx)
                    last_exc = None
                    candidates = []
                    for rate in (48000, int(round(float(info.get("default_samplerate", 48000))))):
                        if rate not in candidates and rate > 0:
                            candidates.append(rate)
                    for rate in candidates:
                        # VB-CABLE WASAPI must be opened as stereo (2 channels): a mono
                        # WASAPI stream comes back pitch-shifted/aliased on this driver.
                        for channels in (2, 1):
                            try:
                                self.vmic = VirtualMicSink(
                                    sd, dev_idx, samplerate=rate, channels=channels
                                )
                                self.out_samplerate = rate
                                self.out_channels = channels
                                break
                            except Exception as exc:  # try mono, then the device default rate
                                last_exc = exc
                                self.vmic = None
                        if self.vmic is not None:
                            break
                    if self.vmic is None:
                        raise last_exc if last_exc is not None else RuntimeError("cannot open output stream")
                    if self.out_samplerate % ZMIC_DEFAULT_RATE == 0:
                        self.resampler = PolyphaseResampler(ZMIC_DEFAULT_RATE, self.out_samplerate)
                    else:
                        self.resampler = StreamResampler(ZMIC_DEFAULT_RATE, self.out_samplerate)
                    self.enabled = True
                    print(
                        f"[virtual-mic] outputting to [{dev_idx}] {info.get('name', virtual_mic_device)} "
                        f"@ {self.out_samplerate} Hz {'stereo' if self.out_channels == 2 else 'mono'} "
                        f"({type(self.resampler).__name__}, {self.vmic.prebuffer_ms} ms prebuffer)",
                        file=sys.stderr,
                    )
                except Exception as exc:
                    print(
                        f"[error] --virtual-mic output failed: {exc}\n"
                        "        Check VB-Audio Virtual Cable installation and "
                        f"device name '{virtual_mic_device}'.\n"
                        "        WAV / --stdout-raw remain available.",
                        file=sys.stderr,
                    )

    def write(self, pcm: bytes) -> None:
        if self.wav is not None:
            self.wav.writeframesraw(pcm)
            self.since_flush += len(pcm)
            if self.since_flush >= 6400:  # ~100ms of audio
                self.wav_file.flush()
                self.since_flush = 0
        if self.stdout_raw:
            sys.stdout.buffer.write(pcm)
            sys.stdout.buffer.flush()
        if self.vmic is not None:
            data = self.resampler.process(pcm) if self.resampler is not None else pcm
            data = expand_mono_channels(data, self.out_channels)
            self.vmic.write(data)

    def close(self) -> None:
        if self.vmic is not None:
            print(
                f"[virtual-mic] closing (underflows={self.vmic.underflows}, "
                f"overflow_bytes={self.vmic.overflow_bytes})",
                file=sys.stderr,
            )
            self.vmic.close()
        if self.wav is not None:
            try:
                self.wav.close()  # finalizes RIFF/WAVE header lengths
            except Exception as exc:
                print(f"[warn] WAV finalize failed: {exc}", file=sys.stderr)
        if self.wav_file is not None:
            try:
                self.wav_file.flush()
                self.wav_file.close()
            except Exception:
                pass


def run_bridge(args: argparse.Namespace, stop_event: threading.Event | None = None) -> int:
    if args.mock:
        print("[mock] local 440Hz ZMIC generator, no adb/device used", file=sys.stderr)
    elif args.transport == "adb-hexdump":
        print(
            "[adb-hexdump] transport: adb shell 'nc 127.0.0.1 PORT | hexdump -v -C' "
            "(exact binary over the device PTY; adb forward not used)",
            file=sys.stderr,
        )
    elif args.setup_forward:
        cmd = [
            args.adb_path,
            "forward",
            f"tcp:{args.port}",
            f"tcp:{args.port}",
        ]
        print(f"[adb] executing: {' '.join(cmd)}", file=sys.stderr)
        try:
            subprocess.run(cmd, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"[error] adb forward failed: {exc}", file=sys.stderr)
            return 2
    else:
        print(
            "[hint] adb forward NOT executed (offline default). For a real device "
            f"run manually: {args.adb_path} forward tcp:{args.port} tcp:{args.port}",
            file=sys.stderr,
        )

    sinks = SinkSet(
        wav_path=args.wav,
        stdout_raw=args.stdout_raw,
        virtual_mic=args.virtual_mic,
        virtual_mic_device=args.virtual_mic_device,
    )
    if not sinks.enabled:
        print(
            "[error] no active sink: pass --wav, --stdout-raw or --virtual-mic "
            "(with sounddevice installed).",
            file=sys.stderr,
        )
        return 2

    parser = ZmicParser()
    start = time.monotonic()
    effective_duration = args.duration if args.duration > 0 else (MOCK_DURATION if args.mock else 0.0)
    deadline = start + effective_duration if effective_duration > 0 else None
    delay = args.reconnect_delay
    reconnect = 0
    last_stat = start
    stat_frames = 0
    stat_drop = 0

    def emit(pcm: bytes) -> None:
        nonlocal stat_frames
        sinks.write(pcm)
        stat_frames += 1

    try:
        while args.transport != "adb-hexdump" or args.mock:
            if stop_event is not None and stop_event.is_set():
                break
            if deadline is not None and time.monotonic() >= deadline:
                break
            try:
                with socket.create_connection(
                    (args.host, args.port), timeout=args.connect_timeout
                ) as sock:
                    sock.settimeout(args.recv_timeout)
                    print(
                        f"[link] connected to {args.host}:{args.port}",
                        file=sys.stderr,
                    )
                    delay = args.reconnect_delay
                    while True:
                        if stop_event is not None and stop_event.is_set():
                            break
                        if deadline is not None and time.monotonic() >= deadline:
                            break
                        try:
                            chunk = sock.recv(8192)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        parser.feed(chunk, emit)
                        now = time.monotonic()
                        if now - last_stat >= 1.0:
                            fps = stat_frames / (now - last_stat)
                            print(
                                f"[stat] fps={fps:.1f} frames={parser.frames} "
                                f"drop={parser.drop} pcm_bytes={parser.bytes} "
                                f"resyncs={parser.resyncs} "
                                f"bad_headers={parser.bad_headers} "
                                f"reconnects={reconnect}",
                                file=sys.stderr,
                            )
                            stat_frames = 0
                            stat_drop = 0
                            last_stat = now
                    parser.finalize()
            except (OSError, ConnectionError) as exc:
                if isinstance(exc, BrokenPipeError):
                    print("[bridge] output pipe closed", file=sys.stderr)
                    break
                reconnect += 1
                print(
                    f"[link] {exc}; reconnect in {delay:.2f}s",
                    file=sys.stderr,
                )
                if stop_event is not None and stop_event.wait(delay):
                    break
                time.sleep(delay)
                delay = min(delay * 2.0, RECONNECT_MAX_DELAY)
        if args.transport == "adb-hexdump" and not args.mock:
            cmd = [
                args.adb_path,
                "shell",
                f"nc 127.0.0.1 {args.port} | hexdump -v -C",
            ]
            while True:
                if stop_event is not None and stop_event.is_set():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    break
                try:
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                    )
                except OSError as exc:
                    reconnect += 1
                    print(
                        f"[adb-hexdump] spawn failed: {exc}; reconnect in {delay:.2f}s",
                        file=sys.stderr,
                    )
                    if stop_event is not None and stop_event.wait(delay):
                        break
                    time.sleep(delay)
                    delay = min(delay * 2.0, RECONNECT_MAX_DELAY)
                    continue
                q: "queue.Queue[object]" = queue.Queue()

                def _reader(p, out_q):
                    try:
                        for raw in p.stdout:
                            chunk = parse_hexdump_line(raw)
                            if chunk:
                                out_q.put(chunk)
                    except Exception as exc:  # pragma: no cover - defensive
                        out_q.put(exc)
                    finally:
                        out_q.put(None)

                def _err_reader(p):
                    try:
                        for raw in p.stderr:
                            text = raw.decode("utf-8", "replace").rstrip()
                            if text:
                                print(f"[adb-hexdump:stderr] {text}", file=sys.stderr)
                    except Exception:
                        pass

                th = threading.Thread(target=_reader, args=(proc, q), daemon=True)
                th.start()
                eth = threading.Thread(target=_err_reader, args=(proc,), daemon=True)
                eth.start()
                while True:
                    if stop_event is not None and stop_event.is_set():
                        break
                    if deadline is not None and time.monotonic() >= deadline:
                        break
                    try:
                        item = q.get(timeout=0.2)
                    except queue.Empty:
                        if proc.poll() is not None and not th.is_alive():
                            break
                        continue
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        print(
                            f"[adb-hexdump] reader error: {item}", file=sys.stderr
                        )
                        break
                    parser.feed(item, emit)
                    now = time.monotonic()
                    if now - last_stat >= 1.0:
                        fps = stat_frames / (now - last_stat)
                        print(
                            f"[stat] fps={fps:.1f} frames={parser.frames} "
                            f"drop={parser.drop} pcm_bytes={parser.bytes} "
                            f"resyncs={parser.resyncs} "
                            f"bad_headers={parser.bad_headers} "
                            f"reconnects={reconnect}",
                            file=sys.stderr,
                        )
                        stat_frames = 0
                        last_stat = now
                if proc.poll() is None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        pass
                th.join(timeout=2)
                eth.join(timeout=2)
                parser.finalize()
                if deadline is not None and time.monotonic() >= deadline:
                    break
                if stop_event is not None and stop_event.is_set():
                    break
                reconnect += 1
                print(
                    f"[adb-hexdump] stream ended (rc={proc.returncode}); "
                    f"reconnect in {delay:.2f}s",
                    file=sys.stderr,
                )
                if stop_event is not None and stop_event.wait(delay):
                    break
                time.sleep(delay)
                delay = min(delay * 2.0, RECONNECT_MAX_DELAY)
    except KeyboardInterrupt:
        print("[bridge] interrupted (finalizing output)", file=sys.stderr)
    except BrokenPipeError:
        print("[bridge] output pipe closed", file=sys.stderr)
    finally:
        sinks.close()

    print(
        f"[done] frames={parser.frames} drop={parser.drop} "
        f"pcm_bytes={parser.bytes} resyncs={parser.resyncs} "
        f"bad_headers={parser.bad_headers} reconnects={reconnect}",
        file=sys.stderr,
    )
    return 0


def mock_zmic_server(
    host: str, port: int, duration: float, stop_event: threading.Event
) -> None:
    """Local loopback TCP generator of 440Hz / 16kHz / 16bit / mono ZMIC frames."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    srv.settimeout(0.2)
    end = time.monotonic() + duration
    try:
        while time.monotonic() < end and not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(0.5)
                sample_idx = 0
                next_tick = time.monotonic()
                while time.monotonic() < end and not stop_event.is_set():
                    pcm = bytearray(ZMIC_FRAME_BYTES)
                    for k in range(ZMIC_FRAME_SAMPLES):
                        t = (sample_idx + k) / float(ZMIC_DEFAULT_RATE)
                        val = int(12000.0 * math.sin(2.0 * math.pi * 440.0 * t))
                        struct.pack_into("<h", pcm, k * 2, val)
                    sample_idx += ZMIC_FRAME_SAMPLES
                    try:
                        conn.sendall(
                            pack_zmic_frame(
                                ZMIC_DEFAULT_RATE,
                                ZMIC_DEFAULT_CH,
                                ZMIC_DEFAULT_BITS,
                                bytes(pcm),
                            )
                        )
                    except OSError:
                        break
                    next_tick += 0.020
                    wait = next_tick - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
    finally:
        srv.close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Receive ZMIC-framed microphone PCM from GS705B sair mic_tee "
            "via TCP/adb forward; pure offline stdlib implementation."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--host", default="127.0.0.1", help="TCP host to connect")
    p.add_argument("--port", type=int, default=19876, help="TCP port to connect")
    p.add_argument(
        "--transport",
        choices=["tcp", "adb-hexdump"],
        default="tcp",
        help=(
            "tcp: connect to --host:--port (needs adb forward); "
            "adb-hexdump: run 'adb shell nc 127.0.0.1 PORT | hexdump -v -C' and decode "
            "on the PC (use when adb forward is unavailable; exact binary, no PTY corruption)"
        ),
    )
    p.add_argument(
        "--wav", default=None, help="write 16kHz/16bit/mono WAV (continuously flushed)"
    )
    p.add_argument(
        "--stdout-raw",
        action="store_true",
        help="write raw little-endian PCM to stdout (pipe to ffmpeg); logs go to stderr",
    )
    p.add_argument(
        "--setup-forward",
        action="store_true",
        help="explicitly run 'adb forward tcp:PORT tcp:PORT' (default: print hint only)",
    )
    p.add_argument("--adb-path", default="adb", help="adb executable path")
    p.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="stop after N seconds (0 = run until interrupted; --mock defaults to 3s)",
    )
    p.add_argument(
        "--virtual-mic",
        action="store_true",
        help="optional sounddevice output to 'CABLE Input'; missing driver does not block WAV/raw",
    )
    p.add_argument(
        "--virtual-mic-device",
        default="CABLE Input",
        help="sounddevice output device name substring (prefers WASAPI) or numeric device index",
    )
    p.add_argument(
        "--mock",
        action="store_true",
        help="local 440Hz ZMIC generator on --host:--port (no real TCP/device/adb)",
    )
    p.add_argument(
        "--loopback-smoke",
        action="store_true",
        help=argparse.SUPPRESS,  # backwards-compatible alias of --mock
    )
    p.add_argument(
        "--connect-timeout", type=float, default=2.0, help="TCP connect timeout (seconds)"
    )
    p.add_argument(
        "--recv-timeout", type=float, default=0.5, help="TCP recv timeout (seconds)"
    )
    p.add_argument(
        "--reconnect-delay",
        type=float,
        default=RECONNECT_DELAY,
        help="initial reconnect backoff (seconds; exponential up to 4s)",
    )
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.loopback_smoke:
        args.mock = True
    if args.mock and args.transport != "tcp":
        print("[error] --mock only supports --transport tcp", file=sys.stderr)
        return 2
    if args.port < 1 or args.port > 65535:
        print("[error] invalid port (must be 1..65535)", file=sys.stderr)
        return 2
    if args.duration < 0:
        print("[error] --duration must be >= 0", file=sys.stderr)
        return 2
    if args.reconnect_delay <= 0 or args.connect_timeout <= 0 or args.recv_timeout <= 0:
        print("[error] timeouts and --reconnect-delay must be > 0", file=sys.stderr)
        return 2
    if not (args.wav or args.stdout_raw or args.virtual_mic):
        print(
            "[error] no sink specified (--wav / --stdout-raw / --virtual-mic)",
            file=sys.stderr,
        )
        return 2

    stop_event = threading.Event()
    if args.mock:
        mock_duration = args.duration if args.duration > 0 else MOCK_DURATION
        th = threading.Thread(
            target=mock_zmic_server,
            args=(args.host, args.port, mock_duration + 1.0, stop_event),
            daemon=True,
        )
        th.start()
        time.sleep(0.05)
        rc = run_bridge(args, stop_event=stop_event)
        stop_event.set()
        th.join(timeout=2.0)
        return rc
    return run_bridge(args)


if __name__ == "__main__":
    sys.exit(main())
