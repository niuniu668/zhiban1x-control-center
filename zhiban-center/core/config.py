"""Application-wide paths, constants, and secret redaction helpers."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_ROOT.parent
# Backwards-compatible alias (same value as REPO_ROOT).
WORKSPACE = REPO_ROOT


def _resolve_python_exe() -> Path:
    env = os.environ.get("ZHIBAN_PYTHON", "").strip()
    if env:
        return Path(env)
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        sibling = exe.with_name("python.exe")
        if sibling.is_file():
            return sibling
    return exe


def _resolve_pythonw_exe() -> Path:
    env = os.environ.get("ZHIBAN_PYTHONW", "").strip()
    if env:
        return Path(env)
    sibling = Path(sys.executable).with_name("pythonw.exe")
    if sibling.is_file():
        return sibling
    found = shutil.which("pythonw")
    return Path(found) if found else Path(sys.executable)


def _resolve_adb_exe() -> Path:
    env = os.environ.get("ZHIBAN_ADB", "").strip()
    if env:
        return Path(env)
    bundled = REPO_ROOT / "tools" / "platform-tools" / "adb.exe"
    if bundled.is_file():
        return bundled
    found = shutil.which("adb")
    return Path(found) if found else Path("adb")


ADB_EXE = _resolve_adb_exe()
ADB_SERIAL = os.environ.get("ZHIBAN_ADB_SERIAL", "").strip()

PYTHON_EXE = _resolve_python_exe()
PYTHONW_EXE = _resolve_pythonw_exe()
POWERSHELL_EXE = Path(os.environ.get(
    "ZHIBAN_POWERSHELL",
    str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
))

ROBOT_MIC_DIR = Path(os.environ.get("ZHIBAN_ROBOT_MIC_DIR", str(REPO_ROOT / "robot-mic")))
BRIDGE_SCRIPT = ROBOT_MIC_DIR / "pc_mic_bridge.py"
SAFE_ROBOT_PS1 = ROBOT_MIC_DIR / "safe_robot.ps1"

MUSIC_CONFIG = Path(os.environ.get("ZHIBAN_MUSIC_CONFIG", str(Path.home() / ".zhiban-speaker" / "config.json")))
MUSIC_DIR = Path(os.environ.get("ZHIBAN_SPEAKER_DIR", r"C:\opt\zhiban-speaker"))
MUSIC_STOP_PS1 = MUSIC_DIR / "stop.ps1"
MUSIC_START_PS1 = MUSIC_DIR / "start.ps1"
MUSIC_LOGS_DIR = MUSIC_DIR / "logs"

_FRAME_DIR = Path(os.environ.get(
    "ZHIBAN_FRAME_DIR",
    str(REPO_ROOT.parent / "zhiban1x-dsh-secondary-screen" / "secondary-screen" / "renderer"),
))
FRAME_START_PS1 = _FRAME_DIR / "start.ps1"
FRAME_RUN_DIR = _FRAME_DIR / "run"

MUSIC_BASE_URL = "http://127.0.0.1:18082"
FRAME_BASE_URL = "http://127.0.0.1:18085"
DSH_BRIDGE_URL = "http://127.0.0.1:18083"

RECORDINGS_DIR = APP_ROOT / "recordings"
LOGS_DIR = APP_ROOT / "logs"
RUN_DIR = APP_ROOT / "run"
EVIDENCE_DIR = APP_ROOT / "evidence"
LOCK_FILE = RUN_DIR / "app.lock"
ICON_FILE = APP_ROOT / "assets" / "zhiban.ico"
DESKTOP_DIR = Path.home() / "Desktop"
DESKTOP_SHORTCUT = DESKTOP_DIR / "智伴控制中心.lnk"

SENSITIVE_KEYS = frozenset({
    "ws_token",
    "navidrome_password",
    "agent_key",
    "token",
    "password",
    "secret",
    "api_key",
    "access_key",
    "authorization",
})

_JSON_SECRET_RE = re.compile(
    r'(?i)("(?:ws_token|navidrome_password|agent_key|token|password|secret|api_key|access_key)"\s*:\s*")([^"\\]*)(")'
)
_KV_SECRET_RE = re.compile(
    r'(?i)((?:ws_token|navidrome_password|agent_key|token|password)\s*[=:]\s*)([^\s,;"\']+)'
)
_LONG_HEX_RE = re.compile(r'(?i)\b([0-9a-f]{32,})\b')


def mask_secret(value: Any) -> str:
    """Mask a secret string while keeping a short prefix/suffix for identification."""
    text = "" if value is None else str(value)
    if not text:
        return ""
    if len(text) <= 8:
        return "***"
    return f"{text[:4]}***{text[-4:]}"


def redact_text(text: str) -> str:
    """Redact credential-like fragments from free-form text (logs, stdout)."""
    if not isinstance(text, str) or not text:
        return text
    out = _JSON_SECRET_RE.sub(lambda m: m.group(1) + mask_secret(m.group(2)) + m.group(3), text)
    out = _KV_SECRET_RE.sub(lambda m: m.group(1) + mask_secret(m.group(2)), out)
    out = _LONG_HEX_RE.sub(lambda m: mask_secret(m.group(1)), out)
    return out


def redact(obj: Any) -> Any:
    """Recursively redact known secret fields in dicts/lists/strings."""
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for key, value in obj.items():
            key_str = str(key)
            if key_str.lower() in SENSITIVE_KEYS:
                result[key_str] = mask_secret(value)
            else:
                result[key_str] = redact(value)
        return result
    if isinstance(obj, list):
        return [redact(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(redact(item) for item in obj)
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def ensure_runtime_dirs() -> None:
    for folder in (RECORDINGS_DIR, LOGS_DIR, RUN_DIR, EVIDENCE_DIR):
        folder.mkdir(parents=True, exist_ok=True)
