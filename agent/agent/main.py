from __future__ import annotations

import argparse
import atexit
import json
import logging
import os
import signal
import sys
import time

from . import lifecycle
from .channels.mock import MockChannel
from .channels.wework import WeworkChannel
from .config import load_config
from .runner import AgentRunner

logger = logging.getLogger("im-relay-agent")
_exit_reason = ""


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


def _exec_restart(reason: str) -> None:
    python = sys.executable
    argv = [python, "-m", "agent.main"] + sys.argv[1:]
    os.environ["IM_RELAY_AGENT_START_REASON"] = reason
    _record_exit(f"restart:{reason}")
    logger.warning("restarting agent process: reason=%s argv=%s", reason, argv)
    os.execv(python, argv)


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

    context = lifecycle.start_context()
    logger.warning("agent process started: %s", json.dumps(context, ensure_ascii=False))

    config = load_config(args.config)
    channel = build_channel(config)

    while True:
        try:
            channel.start()
            break
        except Exception:
            logger.exception("channel start failed, retry in 20s")
            time.sleep(20)
            _exec_restart("start_failed_retry")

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
