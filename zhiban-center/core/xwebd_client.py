"""Serialised, safety-checked xwebd client over adb shell (loopback 127.0.0.1:8080).

Hard safety rules learned on 2026-12-24:
* NEVER pass inner double quotes to adb shell; the device /bin/sh can split words
  and accidentally execute commands such as `reboot`.
* NEVER use `ps w` (hangs the device shell).
* NEVER use `adb forward tcp:... tcp:19876` (unavailable on this device).
* BusyBox v1.23.2 wget has no POST/PUT support, and this device's adb only
  allocates a PTY (`adb shell -T` fails).  Therefore write requests are sent
  by pushing a raw HTTP/1.0 request file to /tmp/.zc_req and running the single
  fixed command `nc 127.0.0.1 8080 < /tmp/.zc_req` (zero quotes, zero pipes).
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import ADB_EXE, ADB_SERIAL, RUN_DIR, redact

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

FORBIDDEN_COMMAND_TOKENS = (
    '"', "\\", "`", "$", "|", ">", "<", ";", "&", "\r", "\n",
    "ps w", "reboot", "poweroff", "halt", "shutdown", "kill", "rm",
)

GET_PREFIX = "wget -qO- http://127.0.0.1:8080/"
NC_FIXED_COMMAND = "nc 127.0.0.1 8080 < /tmp/.zc_req"
REMOTE_REQ_FILE = "/tmp/.zc_req"

# method -> allowed exact path (plus /api/logs?lines=N style query for log routes)
ALLOWED_ROUTES: dict[str, set[str]] = {
    "GET": {
        "/api/ping", "/api/version", "/api/config", "/api/system",
        "/api/services", "/api/diag", "/api/logs",
        "/api/assistant/env", "/api/assistant/status", "/api/assistant/config",
        "/api/assistant/diag", "/api/assistant/logs",
        "/api/backlight", "/api/usb/mode",
    },
    "POST": {
        "/api/assistant/wakeup", "/api/assistant/abort",
        "/api/assistant/media/play", "/api/assistant/media/stop",
        "/api/logs/clean", "/api/assistant/logs/clear",
        "/api/services/toggle", "/api/files/cleanup",
        "/api/reboot", "/api/poweroff",
    },
    "PUT": {
        "/api/assistant/config",
    },
}

# Static read-only commands shared with safe_robot.ps1 (exact whitelist).
STATIC_READONLY_COMMANDS: tuple[str, ...] = (
    "cat /proc/uptime",
    "grep MemFree /proc/meminfo",
    "cat /var/upgrade/.boot_crash_count",
    "ls -l /var/upgrade/.boot_happened /var/upgrade/.boot_alive_marker /var/upgrade/.boot_crash_count",
    "cat /tmp/sair_state.json",
    "pidof dsh_disp sair audio_service",
    "cat /sys/class/power_supply/battery/voltage_now",
    "cat /sys/class/power_supply/atc260x-usb/voltage_now",
    "tail -n 8 /tmp/dsh_disp.log",
    "tail -n 5 /var/upgrade/xiaozhi.log",
    "md5sum /var/upgrade/test.sh",
    "ls -l /var/upgrade/sair",
    "df /var/upgrade",
    "free",
    "ls /var/upgrade/DISABLE_SAIR_PATCH /var/upgrade/sair_wrapper.log /var/upgrade/sair_new /var/upgrade/sair_backup /var/upgrade/sair_old /var/upgrade/.boot_recovery_log /var/upgrade/.watchdog_triggered",
)

STATIC_EXTRA_COMMANDS: tuple[str, ...] = (
    "cat /var/upgrade/sair_agent.conf",
    "tail -n 3 /var/upgrade/sair_agent.log",
    "cat /var/upgrade/wrapper_mode",
)


class CommandSafetyError(ValueError):
    """Raised when a proposed adb shell command fails the safety whitelist."""


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: str
    payload: Any = None
    raw: bytes = b""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


def validate_shell_command(command: str) -> str:
    """Reject any command containing forbidden shell characters or keywords."""
    if not isinstance(command, str) or not command.strip():
        raise CommandSafetyError("empty adb shell command")
    lowered = command.lower()
    for token in FORBIDDEN_COMMAND_TOKENS:
        if token in lowered:
            raise CommandSafetyError(f"forbidden token {token!r} in command")
    if re.search(r"(?i)\b(su|reboot|poweroff|halt|shutdown|kill|killall|rm|ps\s+w)\b", command):
        raise CommandSafetyError("forbidden command keyword")
    return command


def validate_api_route(method: str, path: str) -> tuple[str, str]:
    """Validate method/path pair against the fixed API whitelist."""
    method = method.upper()
    if method not in ALLOWED_ROUTES:
        raise CommandSafetyError(f"method not allowed: {method}")
    base, sep, query = path.partition("?")
    if base not in ALLOWED_ROUTES[method]:
        raise CommandSafetyError(f"path not allowed for {method}: {path}")
    if sep:
        if not re.fullmatch(r"lines=\d{1,4}|source=[12]", query):
            raise CommandSafetyError(f"query not allowed: {query}")
    return method, path


def parse_http_response(raw: bytes) -> HttpResponse:
    """Parse an HTTP/1.x response, tolerating PTY echo and CR artifacts."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "replace")
    status_line = re.search(rb"HTTP/1\.[01]\s+\d{3}", raw)
    if status_line is None:
        raise ValueError("no HTTP status line found in response")
    data = raw[status_line.start():]
    # adb's PTY expands \n to \r\n, so response CRLFs arrive as \r\r\n.
    data = data.replace(b"\r\r\n", b"\n").replace(b"\r\n", b"\n")
    sep = data.find(b"\n\n")
    if sep < 0:
        raise ValueError("no blank line separating headers and body")
    head_bytes, body_bytes = data[:sep], data[sep + 2:]
    head = head_bytes.decode("utf-8", "replace")
    lines = head.split("\n")
    status_match = re.match(r"HTTP/1\.[01]\s+(\d{3})", lines[0].strip())
    if not status_match:
        raise ValueError(f"bad HTTP status line: {lines[0]!r}")
    status = int(status_match.group(1))
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    body = body_bytes.decode("utf-8", "replace")
    payload: Any = None
    text = body.strip()
    if text.startswith(("{", "[")):
        try:
            payload = redact(json.loads(text))
        except json.JSONDecodeError:
            payload = None
    return HttpResponse(status=status, headers=headers, body=redact(body), payload=payload, raw=raw)


def build_http_request(method: str, path: str, body: dict[str, Any] | None = None) -> bytes:
    """Build compact HTTP/1.0 request bytes for xwebd's lightweight parser."""
    method, path = validate_api_route(method, path)
    payload = b"" if body is None else json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    lines = [
        f"{method} {path} HTTP/1.0",
        "Host: 127.0.0.1:8080",
        "Connection: close",
    ]
    if payload:
        lines.append("Content-Type: application/json")
        lines.append(f"Content-Length: {len(payload)}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
    return head + payload


class XwebdClient:
    """Serialised adb shell client for the device's local xwebd server."""

    def __init__(
        self,
        adb_exe: Path | str = ADB_EXE,
        serial: str = ADB_SERIAL,
        get_timeout: float = 5.0,
        write_timeout: float = 6.0,
    ) -> None:
        self.adb_exe = Path(adb_exe)
        self.serial = serial
        self.get_timeout = get_timeout
        self.write_timeout = write_timeout
        self._lock = threading.RLock()
        self._consecutive_failures = 0
        self._last_failure = 0.0

    def _run_adb(self, args: list[str], timeout: float, input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
        cmd = [str(self.adb_exe), *(["-s", self.serial] if self.serial else []), *args]
        return subprocess.run(
            cmd,
            input=input_bytes,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )

    def _backoff_if_needed(self) -> None:
        if self._consecutive_failures >= 2:
            delay = min(20.0, 5.0 * (2 ** (self._consecutive_failures - 2)))
            elapsed = time.monotonic() - self._last_failure
            if elapsed < delay:
                time.sleep(delay - elapsed)

    def _record_result(self, ok: bool) -> None:
        if ok:
            self._consecutive_failures = 0
        else:
            self._consecutive_failures += 1
            self._last_failure = time.monotonic()

    def get(self, path: str, timeout: float | None = None) -> Any:
        """GET an allowed API path via BusyBox wget (returns parsed JSON or text)."""
        method, path = validate_api_route("GET", path)
        command = validate_shell_command(GET_PREFIX + path.lstrip("/"))
        self._backoff_if_needed()
        with self._lock:
            try:
                proc = self._run_adb(["shell", command], timeout or self.get_timeout)
                if proc.returncode != 0:
                    raise RuntimeError(f"adb exit {proc.returncode}: {redact(proc.stderr.decode('utf-8', 'replace').strip())}")
                text = proc.stdout.decode("utf-8", "replace").strip()
                if not text:
                    raise RuntimeError("empty response from xwebd")
                if text.startswith("wget:") or "server returned error" in text:
                    raise RuntimeError(redact(text))
                try:
                    result = redact(json.loads(text))
                except json.JSONDecodeError:
                    result = redact(text)
                self._record_result(True)
                return result
            except Exception:
                self._record_result(False)
                raise

    def run_static_readonly(self, command: str, timeout: float = 5.0) -> str:
        """Execute a single exact whitelisted read-only static device command."""
        if command not in STATIC_READONLY_COMMANDS + STATIC_EXTRA_COMMANDS:
            raise CommandSafetyError(f"static command not whitelisted: {command}")
        validate_shell_command(command)
        self._backoff_if_needed()
        with self._lock:
            try:
                proc = self._run_adb(["shell", command], timeout)
                if proc.returncode != 0:
                    raise RuntimeError(f"adb exit {proc.returncode}: {redact(proc.stderr.decode('utf-8', 'replace').strip())}")
                self._record_result(True)
                return redact(proc.stdout.decode("utf-8", "replace").strip())
            except Exception:
                self._record_result(False)
                raise

    def _request_via_nc(self, method: str, path: str, body: dict[str, Any] | None = None,
                        timeout: float | None = None) -> HttpResponse:
        """Send an HTTP/1.0 request through nc using a fixed command and pushed request file."""
        raw_request = build_http_request(method, path, body)
        # Exact fixed command whitelist: the only accepted redirection on the device.
        cmd = NC_FIXED_COMMAND
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        local_req = RUN_DIR / "xwebd_request.tmp"
        local_req.write_bytes(raw_request)
        self._backoff_if_needed()
        with self._lock:
            try:
                push = self._run_adb(["push", str(local_req), REMOTE_REQ_FILE], timeout or self.write_timeout)
                if push.returncode != 0:
                    raise RuntimeError(f"adb push failed: {redact(push.stderr.decode('utf-8', 'replace').strip())}")
                proc = self._run_adb(["shell", cmd], timeout or self.write_timeout)
                if not proc.stdout.strip():
                    raise RuntimeError(
                        f"nc returned no response (rc={proc.returncode}): "
                        f"{redact(proc.stderr.decode('utf-8', 'replace').strip())}"
                    )
                self._record_result(True)
                return parse_http_response(proc.stdout)
            except Exception:
                self._record_result(False)
                raise

    def request(self, method: str, path: str, body: dict[str, Any] | None = None,
                timeout: float | None = None) -> HttpResponse | Any:
        """GET via wget; POST/PUT via nc. Results are redacted."""
        method, path = validate_api_route(method, path)
        if method == "GET":
            return self.get(path, timeout=timeout)
        return self._request_via_nc(method, path, body, timeout=timeout)

    def ping(self) -> bool:
        try:
            res = self.get("/api/ping", timeout=3.0)
            return bool(isinstance(res, dict) and res.get("ok"))
        except Exception:
            return False
