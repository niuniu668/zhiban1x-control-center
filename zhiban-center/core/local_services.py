"""Local Windows HTTP services, network detection, and reversible music-web config repair."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import (
    DSH_BRIDGE_URL,
    FRAME_BASE_URL,
    MUSIC_BASE_URL,
    MUSIC_CONFIG,
    MUSIC_START_PS1,
    MUSIC_STOP_PS1,
    POWERSHELL_EXE,
    redact,
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class ServiceError(RuntimeError):
    """Local service is unreachable or returned an error."""


def http_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None,
              timeout: float = 3.0) -> Any:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ServiceError(f"{url} unreachable: {exc}") from exc
    try:
        return redact(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise ServiceError(f"{url} returned invalid JSON") from exc


def http_bytes(url: str, timeout: float = 2.0) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ServiceError(f"{url} unreachable: {exc}") from exc


def get_music_status(timeout: float = 3.0) -> dict[str, Any]:
    return http_json(f"{MUSIC_BASE_URL}/api/status", timeout=timeout)


def get_music_live_status(timeout: float = 3.0) -> dict[str, Any]:
    return http_json(f"{MUSIC_BASE_URL}/api/live/status", timeout=timeout)


def get_frame_healthz(timeout: float = 2.0) -> dict[str, Any]:
    return http_json(f"{FRAME_BASE_URL}/healthz", timeout=timeout)


def get_frame_state(timeout: float = 2.0) -> dict[str, Any]:
    return http_json(f"{FRAME_BASE_URL}/api/state", timeout=timeout)


def get_frame_preview(timeout: float = 2.0) -> bytes:
    return http_bytes(f"{FRAME_BASE_URL}/preview.png?t={int(time.time() * 1000)}", timeout=timeout)


def set_frame_hide_content(hide: bool, timeout: float = 3.0) -> Any:
    return http_json(f"{FRAME_BASE_URL}/api/settings", method="POST",
                     payload={"hide_content": bool(hide)}, timeout=timeout)


def get_dsh_bridge_state(timeout: float = 2.0) -> Any:
    return http_json(f"{DSH_BRIDGE_URL}/api/state", timeout=timeout)


def detect_local_ip_for(robot_ip: str) -> str:
    """Find the outbound local IP toward the robot without sending any packets."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((robot_ip, 80))
        return s.getsockname()[0]
    finally:
        s.close()


def list_local_ips() -> list[str]:
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


def read_music_config(path: Path | str = MUSIC_CONFIG) -> dict[str, Any]:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("music-web config is not a JSON object")
    return cfg


def detect_network_mismatch(
    music_status: dict[str, Any] | None,
    robot_wifi_ip: str | None,
    local_ip: str | None = None,
) -> dict[str, Any]:
    """Compare music-web configured addresses against live network facts."""
    status = music_status or {}
    expected_local = local_ip or (detect_local_ip_for(robot_wifi_ip) if robot_wifi_ip else "")
    expected_robot = robot_wifi_ip or ""
    media_host = str(status.get("media_host", ""))
    robot_source_ip = str(status.get("robot_source_ip", ""))
    agent = status.get("agent") or {}
    agent_online = bool(agent.get("online", False))
    last_seen = agent.get("last_seen_seconds")

    reasons: list[str] = []
    if expected_local and media_host != expected_local:
        reasons.append(f"media_host {media_host} != 本机路由 IP {expected_local}")
    if expected_robot and robot_source_ip != expected_robot:
        reasons.append(f"robot_source_ip {robot_source_ip} != 机器人 Wi-Fi {expected_robot}")
    if not agent_online and isinstance(last_seen, (int, float)) and last_seen > 35:
        reasons.append(f"agent.online=false（last_seen_seconds={last_seen:.0f}）")
    elif not agent_online and last_seen is None:
        reasons.append("agent.online=false")

    return {
        "mismatch": bool(reasons),
        "reasons": reasons,
        "media_host": media_host,
        "robot_source_ip": robot_source_ip,
        "expected_media_host": expected_local,
        "expected_robot_source_ip": expected_robot,
        "agent_online": agent_online,
        "last_seen_seconds": last_seen,
        "agent": agent,
    }


def backup_music_config(config_path: Path | str = MUSIC_CONFIG) -> Path:
    src = Path(config_path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = src.with_name(f"{src.name}.bak-{stamp}")
    shutil.copy2(src, dest)
    return dest


def atomic_update_music_config(
    updates: dict[str, Any],
    config_path: Path | str = MUSIC_CONFIG,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Back up and atomically update only the specified config.json keys."""
    src = Path(config_path)
    before = read_music_config(src)
    after = dict(before)
    for key, value in updates.items():
        if key not in ("media_host", "robot_source_ip"):
            raise ValueError(f"refusing to update unexpected config key: {key}")
        after[key] = str(value)
    backup = backup_music_config(src) if create_backup else None
    tmp = src.with_name(src.name + ".tmp")
    tmp.write_text(json.dumps(after, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    try:
        check = json.loads(tmp.read_text(encoding="utf-8"))
        if not isinstance(check, dict) or check != after:
            raise ValueError("temporary config verification failed")
        os.replace(tmp, src)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "backup": str(backup) if backup else "",
        "before": {k: before.get(k) for k in updates},
        "after": {k: after.get(k) for k in updates},
        "config": redact(after),
    }


def _run_powershell(script: Path, timeout: float = 30.0) -> tuple[int, str]:
    if not script.is_file():
        raise ServiceError(f"script not found: {script}")
    proc = subprocess.run(
        [str(POWERSHELL_EXE), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
    return proc.returncode, redact(out)


def stop_music_web() -> tuple[int, str]:
    return _run_powershell(MUSIC_STOP_PS1, timeout=25.0)


def start_music_web() -> tuple[int, str]:
    return _run_powershell(MUSIC_START_PS1, timeout=30.0)


def restart_music_web() -> str:
    stop_rc, stop_out = stop_music_web()
    time.sleep(1.0)
    start_rc, start_out = start_music_web()
    return f"stop(rc={stop_rc}): {stop_out}\nstart(rc={start_rc}): {start_out}"


def rollback_music_config(backup_path: Path | str) -> str:
    backup = Path(backup_path)
    if not backup.is_file():
        raise ServiceError(f"backup file missing: {backup}")
    shutil.copy2(backup, MUSIC_CONFIG)
    return restart_music_web()


def list_sound_devices() -> list[dict[str, Any]]:
    try:
        import sounddevice as sd
    except Exception:
        return []
    result: list[dict[str, Any]] = []
    for idx, dev in enumerate(sd.query_devices()):
        result.append({
            "index": idx,
            "name": dev.get("name", ""),
            "hostapi": sd.query_hostapis(dev.get("hostapi", 0)).get("name", ""),
            "max_output_channels": dev.get("max_output_channels", 0),
            "max_input_channels": dev.get("max_input_channels", 0),
        })
    return result


def find_bridge_processes() -> list[dict[str, Any]]:
    """Find pc_mic_bridge.py / adb nc processes using PowerShell CIM (no adb shell)."""
    script = (
        "Get-CimInstance Win32_Process | Where-Object { "
        "($_.Name -like 'python*' -and $_.CommandLine -like '*pc_mic_bridge.py*') -or "
        "($_.Name -like 'adb*' -and $_.CommandLine -like '*19876*') "
        "} | Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            [str(POWERSHELL_EXE), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return []
    out = proc.stdout.decode("utf-8", "replace").strip()
    if not out:
        return []
    try:
        data = json.loads(out)
        return data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        return []
