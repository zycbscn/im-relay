"""Agent 进程生命周期记录：启动原因、父进程、上次退出方式。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_FILE = BASE_DIR / "data" / "agent.state.json"


def process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        line = (result.stdout or "").strip().splitlines()
        if line and "," in line[0]:
            return line[0].split(",")[0].strip('"')
    except Exception:
        pass
    return ""


def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(reason: str, extra: dict | None = None) -> None:
    payload = {
        "pid": os.getpid(),
        "exit_reason": reason,
        "exit_at": datetime.now().isoformat(timespec="seconds"),
    }
    if extra:
        payload.update(extra)
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


def start_context() -> dict:
    ppid = os.getppid()
    reason = os.environ.get("IM_RELAY_AGENT_START_REASON", "manual_start")
    previous = read_state()
    return {
        "pid": os.getpid(),
        "ppid": ppid,
        "parent": process_name(ppid),
        "reason": reason,
        "python": sys.executable,
        "argv": " ".join(sys.argv),
        "previous_exit": previous.get("exit_reason", "unknown(强杀或首次启动)"),
        "previous_pid": previous.get("pid", 0),
        "previous_exit_at": previous.get("exit_at", ""),
    }
