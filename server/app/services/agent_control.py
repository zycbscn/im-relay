from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
AGENT_DIR = Path(os.environ.get("IM_RELAY_AGENT_DIR", BASE_DIR / "agent"))
CONFIG_PATH = Path(os.environ.get("IM_RELAY_AGENT_CONFIG", AGENT_DIR / "config.yaml"))
DATA_DIR = AGENT_DIR / "data"
PID_FILE = DATA_DIR / "agent.pid"
LOG_FILE = DATA_DIR / "agent.log"
STOP_FILE = DATA_DIR / "stop.flag"
def _default_python() -> Path:
    candidates = [
        Path(
            r"C:\Users\zycbs\AppData\Local\YunshuChat\versions\0365f794cfbe35db\runtime\python\python.exe"
        ),
        AGENT_DIR / ".venv310" / "Scripts" / "python.exe",
        AGENT_DIR / ".venv" / "Scripts" / "python.exe",
        AGENT_DIR / ".venv310" / "bin" / "python",
        AGENT_DIR / ".venv" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[1]


PYTHON_EXE = (
    Path(os.environ["IM_RELAY_AGENT_PYTHON"])
    if os.environ.get("IM_RELAY_AGENT_PYTHON")
    else _default_python()
)

DEFAULTS: dict[str, Any] = {
    "server": {"base_url": "http://127.0.0.1:8010", "token": "dev-agent-token", "timeout": 15},
    "identity": {"agent_id": "agent-local", "client_id": "client-local", "account_id": "", "version": "0.1.0"},
    "channel": {
        "type": "mock",
        "wework": {
            "install_path": r"C:\WXWork\WXWork.exe",
            "version": "4.0.8.6027",
            "smart": True,
            "wait_login_seconds": 45,
            "warmup_seconds": 2,
        },
    },
    "claim_interval": 2,
    "lease_seconds": 60,
    "execution_lease_seconds": 120,
    "heartbeat_seconds": 30,
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def read_config() -> dict[str, Any]:
    raw: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return _deep_merge(DEFAULTS, raw)


def write_config(data: dict[str, Any]) -> dict[str, Any]:
    merged = _deep_merge(DEFAULTS, data)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        yaml.safe_dump(merged, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return merged


def _is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return str(pid) in (out.stdout or "")
    except Exception:
        return False


def current_pid() -> int:
    if PID_FILE.exists():
        try:
            return int(PID_FILE.read_text(encoding="utf-8").strip() or 0)
        except ValueError:
            return 0
    return 0


def _find_running_agent() -> int:
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" "
        "| Where-Object { $_.CommandLine -like '*agent.main*' } "
        "| Select-Object -First 1 -ExpandProperty ProcessId"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        digits = "".join(ch for ch in (out.stdout or "").strip() if ch.isdigit())
        return int(digits) if digits else 0
    except Exception:
        return 0


def status() -> dict[str, Any]:
    pid = current_pid()
    if not _is_alive(pid):
        discovered = _find_running_agent()
        if discovered:
            pid = discovered
            try:
                PID_FILE.parent.mkdir(parents=True, exist_ok=True)
                PID_FILE.write_text(str(pid), encoding="utf-8")
            except OSError:
                pass
    running = _is_alive(pid)
    config = read_config()
    return {
        "running": running,
        "pid": pid if running else 0,
        "python": str(PYTHON_EXE),
        "python_exists": PYTHON_EXE.exists(),
        "config_path": str(CONFIG_PATH),
        "channel": config.get("channel", {}).get("type", "mock"),
        "client_uid": f"{config.get('identity', {}).get('agent_id', '')}:{config.get('identity', {}).get('client_id', '')}",
        "log_file": str(LOG_FILE),
    }


def start(reason: str = "relay_api_start") -> dict[str, Any]:
    state = status()
    if state["running"]:
        return state
    discovered = _find_running_agent()
    if discovered:
        PID_FILE.write_text(str(discovered), encoding="utf-8")
        return status()
    if not PYTHON_EXE.exists():
        raise RuntimeError(f"agent_python_missing: {PYTHON_EXE}")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_FILE.open("a", encoding="utf-8")
    creation = 0
    if sys.platform == "win32":
        creation = subprocess.CREATE_NO_WINDOW
    env = dict(os.environ)
    env["IM_RELAY_AGENT_START_REASON"] = reason
    process = subprocess.Popen(
        [str(PYTHON_EXE), "-m", "agent.main", "--config", str(CONFIG_PATH)],
        cwd=str(AGENT_DIR),
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=creation,
        env=env,
    )
    PID_FILE.write_text(str(process.pid), encoding="utf-8")
    time.sleep(1.5)
    return status()


def stop() -> dict[str, Any]:
    pid = current_pid()
    if pid and _is_alive(pid):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            STOP_FILE.write_text("stop", encoding="utf-8")
        except OSError:
            pass
        graceful = False
        for _ in range(10):
            time.sleep(0.5)
            if not _is_alive(pid):
                graceful = True
                break
        if not graceful:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
            time.sleep(1)
        try:
            STOP_FILE.unlink()
        except OSError:
            pass
    PID_FILE.write_text("0", encoding="utf-8")
    return status()


def restart() -> dict[str, Any]:
    stop()
    time.sleep(1)
    return start(reason="relay_api_restart")


def tail_log(lines: int = 200) -> str:
    if not LOG_FILE.exists():
        return ""
    content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(content[-max(10, min(lines, 2000)):])