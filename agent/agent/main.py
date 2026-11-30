from __future__ import annotations

import argparse
import atexit
import json
import logging
import os
import signal
import subprocess
import sys
import time

from . import lifecycle
from .channels.mock import MockChannel
from .channels.wework import WeworkChannel
from .config import load_config
from .runner import AgentRunner

logger = logging.getLogger("im-relay-agent")
_exit_reason = ""
MAX_START_ATTEMPTS = 30


def _record_exit(reason: str) -> None:
    global _exit_reason
    if _exit_reason:
        return
    _exit_reason = reason
    lifecycle.write_state(reason)
    logger.warning("agent process exit recorded: %s", reason)


def _handle_uncaught(exc_type, exc_value, tb) -> None:
    _record_exit(f"uncaught:{exc_type.__name__}")
    sys.__excepthook__(exc_type, exc_value, tb)


def _spawn_replacement(reason: str) -> bool:
    """启动接替进程并立即退出本进程（避免 execv 在 Windows 上残留旧进程）。"""
    python = sys.executable
    argv = [python, "-m", "agent.main"] + sys.argv[1:]
    os.environ["IM_RELAY_AGENT_START_REASON"] = reason
    os.environ["IM_RELAY_AGENT_REPLACE_PID"] = str(os.getpid())
    _record_exit(f"restart:{reason}")
    try:
        creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        log_path = lifecycle.BASE_DIR / "data" / "agent.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        stream = open(log_path, "a", encoding="utf-8", errors="replace")
        subprocess.Popen(
            argv,
            cwd=os.getcwd(),
            creationflags=creation,
            stdout=stream,
            stderr=subprocess.STDOUT,
            close_fds=False,
        )
        logger.warning("spawned replacement agent process: reason=%s", reason)
        return True
    except Exception:
        logger.exception("spawn replacement failed")
        return False


def _is_process_alive(pid: int) -> bool:
    import ctypes

    if pid <= 0:
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    handle = ctypes.windll.kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return code.value == STILL_ACTIVE
        return False
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def _force_kill(pid: int) -> bool:
    """强制结束进程：TerminateProcess + PowerShell 兜底，并确认真的退出。"""
    import ctypes

    if not _is_process_alive(pid):
        return True
    PROCESS_TERMINATE = 0x0001
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if handle:
        try:
            ctypes.windll.kernel32.TerminateProcess(handle, 1)
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    for _ in range(12):
        time.sleep(0.25)
        if not _is_process_alive(pid):
            return True
    try:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).Kill()",
            ],
            capture_output=True,
            timeout=15,
        )
    except Exception:
        pass
    time.sleep(1)
    return not _is_process_alive(pid)


def _kill_replaced_process() -> None:
    """接替进程负责清掉上一位（旧进程可能卡在 C 扩展里退不掉）。"""
    value = os.environ.get("IM_RELAY_AGENT_REPLACE_PID", "")
    os.environ.pop("IM_RELAY_AGENT_REPLACE_PID", None)
    if not value.isdigit():
        return
    pid = int(value)
    if pid <= 0 or pid == os.getpid():
        return
    if _force_kill(pid):
        logger.warning("terminated replaced agent process pid=%s", pid)
    else:
        logger.error("failed to terminate replaced agent process pid=%s", pid)


def build_channel(config):
    if config.channel.type == "wework":
        return WeworkChannel(config.channel.wework)
    return MockChannel()


def main() -> int:
    parser = argparse.ArgumentParser(description="IM Relay local agent")
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    sys.excepthook = _handle_uncaught
    atexit.register(lambda: _record_exit("normal_exit"))
    _kill_replaced_process()

    context = lifecycle.start_context()
    logger.warning("agent process started: %s", json.dumps(context, ensure_ascii=False))

    config = load_config(args.config)
    channel = build_channel(config)

    attempts = 0
    while True:
        try:
            channel.start()
            break
        except Exception:
            attempts += 1
            delay = min(60, 15 * attempts)
            logger.exception(
                "channel start failed (%s/%s), retry in %ss",
                attempts,
                MAX_START_ATTEMPTS,
                delay,
            )
            if attempts >= MAX_START_ATTEMPTS:
                logger.error("channel start failed too many times, stop retrying")
                _record_exit("start_failed_giveup")
                return 1
            time.sleep(delay)
            _spawn_replacement("start_failed_retry")
            os._exit(0)

    runner = AgentRunner(config, channel)

    def _shutdown(signum, _frame):
        _record_exit(f"signal:{signum}")
        runner.stop()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    runner.start()
    try:
        runner.run_forever()
    finally:
        runner.stop()
    _record_exit(getattr(runner, "_stop_reason", "") or "normal_exit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())