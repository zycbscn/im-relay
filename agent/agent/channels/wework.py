from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any

from .base import ChannelAdapter, InboundMessage, SendResult

os_import_error: str | None = None
try:
    import ntwork
except Exception as exc:  # pragma: no cover - optional dependency
    ntwork = None
    os_import_error = str(exc)

MESSAGE_TYPES: list[int] = []
logger = logging.getLogger("im-relay-agent")


def _collect_pages(fetch, page_size: int = 200, max_pages: int = 50) -> list[dict]:
    items: list[dict] = []
    for page in range(1, max_pages + 1):
        response = fetch(page, page_size) or {}
        batch = response.get("room_list") or response.get("contact_list") or []
        if not isinstance(batch, list) or not batch:
            break
        items.extend(batch)
        if len(batch) < page_size:
            break
    return items


class WeworkChannel(ChannelAdapter):
    name = "wework"
    supported_actions = {"send_text", "send_image", "send_file"}

    def __init__(self, config) -> None:
        super().__init__()
        self.config = config
        self.wework = None
        self.login_info: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._reinject_lock = threading.Lock()
        self._reinject_reason = ""
        self._reinject_event = threading.Event()
        self._pid = 0
        self._at_nicknames: set[str] = set()

    def _require_ntwork(self):
        if ntwork is None:
            raise RuntimeError(
                "ntwork_unavailable: install the ntwork package and a matching WeCom client version"
            )
        return ntwork

    def start(self) -> None:
        self._start_instance()
        self._start_watchdog()

    def _start_instance(self) -> None:
        library = self._require_ntwork()
        library.set_wework_exe_path(
            wework_exe_path=self.config.install_path or None,
            wework_version=self.config.version,
        )
        if self.wework is not None:
            try:
                library.exit_()
            except Exception:
                pass
            self.wework = None

        instance = library.WeWork()
        target_pid = self._find_wework_pid()
        if target_pid:
            attached = instance.attach(target_pid)
            logger.info(
                "attach wework pid=%s result=%s (picked largest memory)",
                target_pid,
                attached,
            )
            if not attached:
                logger.warning("attach failed, fallback to open(smart)")
                instance.open(self.config.smart)
        else:
            instance.open(self.config.smart)

        deadline = time.time() + max(15, self.config.wait_login_seconds)
        info: dict[str, Any] = {}
        while time.time() < deadline:
            try:
                info = instance.get_login_info() or {}
            except Exception:
                info = {}
            if info:
                break
            time.sleep(1)
        if not info:
            raise RuntimeError("wework_login_failed")

        self.wework = instance
        self.login_info = info
        self._pid = int(getattr(instance, "pid", 0) or 0)

        def _message_callback(*args) -> None:
            payload = args[-1] if args else None
            if isinstance(payload, dict):
                self._on_message(payload)

        message_types = [
            library.MT_RECV_TEXT_MSG,
            library.MT_RECV_IMAGE_MSG,
            library.MT_RECV_FILE_MSG,
        ]
        instance.msg_register(message_types)(_message_callback)

        def _quit_callback(*_args) -> None:
            self._reinject_reason = "wework_quit"
            self._reinject_event.set()
            logger.warning("wework reported quit event, will reinject")

        instance.msg_register([library.MT_RECV_WEWORK_QUIT_MSG])(_quit_callback)

        self._reinject_reason = ""
        self._reinject_event.clear()
        if self.config.warmup_seconds:
            time.sleep(self.config.warmup_seconds)
        logger.info("wework attached pid=%s user=%s", self._pid, info.get("username"))

    @staticmethod
    def _find_wework_pid() -> int:
        """选择内存最大的企业微信进程（主进程），避免注入到残留空壳进程。"""
        script = (
            "Get-Process -Name WXWork -ErrorAction SilentlyContinue | "
            "Sort-Object -Property WorkingSet64 -Descending | "
            "Select-Object -First 1 -ExpandProperty Id"
        )
        try:
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=15,
            )
            digits = "".join(ch for ch in (completed.stdout or "").strip() if ch.isdigit())
            return int(digits) if digits else 0
        except Exception:
            logger.warning("find wework pid failed", exc_info=True)
            return 0

    def _start_watchdog(self) -> None:
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop, daemon=True, name="wework-watchdog"
        )
        self._watchdog_thread.start()

    @staticmethod
    def _pid_alive(pid: int) -> bool:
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

    def _watchdog_loop(self) -> None:
        failures = 0
        while not self._watchdog_stop.is_set():
            signaled = self._reinject_event.wait(10)
            self._reinject_event.clear()
            if self._watchdog_stop.is_set():
                break
            reason = self._reinject_reason
            if not reason and not self._pid_alive(self._pid):
                reason = "wework_process_changed"
            if not reason:
                continue
            logger.warning("wework channel needs restart: %s", reason)
            self._restart_process(reason)
            return

    @staticmethod
    def _restart_process(reason: str = "wework_changed") -> None:
        from .. import lifecycle

        python = sys.executable
        argv = [python, "-m", "agent.main"] + sys.argv[1:]
        trigger = f"watchdog:{reason}"
        os.environ["IM_RELAY_AGENT_START_REASON"] = trigger
        lifecycle.write_state(f"restart:{reason}")
        logger.warning("restarting agent process to reinitialize ntwork: %s", trigger)
        os.environ["IM_RELAY_AGENT_REPLACE_PID"] = str(os.getpid())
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
            logger.warning("spawned replacement agent process: %s", trigger)
        except Exception:
            logger.exception("spawn replacement failed")
        os._exit(0)

    def stop(self) -> None:
        self._watchdog_stop.set()
        self._reinject_event.set()
        if ntwork is not None and self.wework is not None:
            try:
                ntwork.exit_()
            except Exception:
                pass
        self.wework = None

    def _self_names(self) -> set[str]:
        info = self.login_info or {}
        names = {
            str(info.get("username") or ""),
            str(info.get("nickname") or ""),
            str(info.get("acctid") or ""),
            str(info.get("user_id") or ""),
        }
        return {name.strip() for name in names if name and name.strip()}

    def _at_prefix_names(self) -> set[str]:
        """兜底判定 @ 前缀用的名字集合：自身标识 + 群内自己的昵称。"""
        names = self._self_names()
        # 补充常见机器人昵称与群内自己当前的成员昵称（通过 last_at_nicknames 记录）
        names.update({"助手", "机器人"})
        return names

    def _is_at_self(self, at_list: list, content: str = "") -> bool:
        names = self._self_names()
        for item in at_list:
            if isinstance(item, dict):
                candidates = [
                    str(item.get("nickname") or ""),
                    str(item.get("user_id") or ""),
                    str(item.get("username") or ""),
                ]
            else:
                candidates = [str(item or "")]
            for candidate in candidates:
                text = candidate.strip().lstrip("@").strip()
                if not text:
                    continue
                if text in names or any(name in text or text in name for name in names):
                    self._remember_at_nick(candidate.strip())
                    return True
        # 兜底：企微未上报结构化 @ 数据时，按正文开头的 @名字 文本判断
        if not at_list and content:
            for name in self._at_prefix_names():
                prefix = "@" + name
                if content.startswith(prefix):
                    return True
        return False

    def _remember_at_nick(self, nick: str) -> None:
        """记录企微消息中自己被 @ 时使用的昵称（如群昵称『助手』），用于兜底匹配。"""
        text = (nick or "").strip().lstrip("@").strip()
        if not text or text == str((self.login_info or {}).get("user_id") or ""):
            return
        self._at_nicknames.add(text)

    @staticmethod
    def _normalize_at_list(at_list: list) -> list[str]:
        result: list[str] = []
        for item in at_list:
            if isinstance(item, dict):
                name = str(item.get("nickname") or item.get("user_id") or "").strip()
            else:
                name = str(item or "").strip()
            if name:
                result.append(name)
        return result

    def _on_message(self, message: dict) -> None:
        data = (message or {}).get("data") or {}
        message_type = str((message or {}).get("type") or "")
        conversation_id = str(data.get("conversation_id") or data.get("room_conversation_id") or "")
        if not conversation_id:
            return
        content = str(data.get("content") or "")
        if message_type not in ("11041", "11042", "11043", "11044", "11045"):
            return
        raw_at_list = data.get("at_list") or []
        at_list = self._normalize_at_list(raw_at_list)
        self_user_id = str((self.login_info or {}).get("user_id") or "")
        sender_id = str(data.get("sender") or "")
        self.emit_inbound(
            InboundMessage(
                conversation_id=conversation_id,
                conversation_type="group" if conversation_id.startswith("R:") else "internal_contact",
                sender_id=sender_id,
                sender_name=str(data.get("sender_name") or ""),
                content=content,
                message_type={
                    "11041": "text",
                    "11042": "image",
                    "11043": "video",
                    "11044": "voice",
                    "11045": "file",
                }.get(message_type, "text"),
                message_id=str(data.get("server_id") or data.get("msgid") or ""),
                is_at=self._is_at_self(raw_at_list, content),
                at_list=at_list,
                is_self=bool(self_user_id) and sender_id == self_user_id,
            )
        )

    def _collect_rooms(self) -> list[dict]:
        if self.wework is None:
            return []
        for attempt in range(4):
            try:
                rooms = _collect_pages(
                    lambda page, size: self.wework.get_rooms(page_num=page, page_size=size)
                )
            except Exception:
                logger.warning(
                    "collect rooms attempt %s failed", attempt + 1, exc_info=True
                )
                rooms = []
            if rooms:
                return rooms
            logger.info("collect rooms attempt %s returned empty", attempt + 1)
            time.sleep(1.5 + attempt)
        return []

    def members(self, rooms: list[dict] | None = None) -> dict[str, list[dict[str, str]]]:
        result: dict[str, list[dict[str, str]]] = {}
        if self.wework is None:
            return result
        for room in (rooms if rooms is not None else self._collect_rooms()):
            conversation_id = str(room.get("conversation_id") or "")
            if not conversation_id.startswith("R:"):
                continue
            try:
                data = self.wework.get_room_members(conversation_id, page_num=1, page_size=200) or {}
            except Exception:
                continue
            batch = data.get("member_list") or data.get("members") or []
            members = []
            for item in batch:
                if not isinstance(item, dict):
                    continue
                user_id = str(item.get("user_id") or "")
                name = str(item.get("nickname") or item.get("username") or item.get("realname") or "")
                if user_id and name:
                    members.append({"user_id": user_id, "name": name})
            if members:
                result[conversation_id] = members
                logger.debug("room members %s: %d", conversation_id, len(members))
        return result

    def directory(self) -> dict[str, list[dict[str, Any]]]:
        if self.wework is None:
            return {"groups": [], "conversations": [], "members": {}}
        groups: list[dict[str, Any]] = []
        conversations: list[dict[str, Any]] = []
        try:
            rooms = self._collect_rooms()
            for room in rooms:
                room_id = str(room.get("conversation_id") or "")
                if room_id.startswith("R:"):
                    groups.append(
                        {"conversation_id": room_id, "group_name": str(room.get("nickname") or "")}
                    )
        except Exception:
            pass
        try:
            contacts = _collect_pages(
                lambda page, size: self.wework.get_external_contacts(page_num=page, page_size=size)
            )
            for contact in contacts:
                conversation_id = str(contact.get("conversation_id") or "")
                if conversation_id:
                    conversations.append(
                        {
                            "conversation_id": conversation_id,
                            "conversation_type": str(contact.get("contact_type") or "external_contact"),
                            "conversation_name": str(
                                contact.get("remark") or contact.get("username") or ""
                            ),
                            "sendable": True,
                        }
                    )
        except Exception:
            pass
        user_id = str(self.login_info.get("user_id") or "")
        if user_id:
            conversations.append(
                {
                    "conversation_id": f"S:{user_id}_{user_id}",
                    "conversation_type": "self",
                    "conversation_name": str(self.login_info.get("nickname") or user_id),
                    "sendable": True,
                }
            )
        return {
            "groups": groups,
            "conversations": conversations,
            "members": self.members(rooms),
        }

    def _target_id(self, target: dict[str, Any]) -> str:
        return str(target.get("conversation_id") or "")

    def send_text(
        self,
        target: dict[str, Any],
        content: str,
        at_user_ids: list[str] | None = None,
        at_all: bool = False,
    ) -> SendResult:
        if self.wework is None:
            return SendResult("not_performed", error_code="channel_not_started")
        try:
            with self._lock:
                target_id = self._target_id(target)
                if at_user_ids and target_id.startswith("R:"):
                    result = self.wework.send_room_at_msg(target_id, content, at_user_ids)
                elif at_all and target_id.startswith("R:"):
                    result = self.wework.send_room_at_msg(target_id, content, ["@all"])
                else:
                    result = self.wework.send_text(target_id, content)
        except Exception as exc:
            return SendResult(
                "uncertain",
                error_code="native_send_exception",
                error_message=str(exc)[:500],
                primitive_invoked=True,
                primitive_name="send_text",
            )
        if result is True or (isinstance(result, dict) and result.get("ok")):
            return SendResult(
                "performed",
                provider_reference="ntwork",
                primitive_invoked=True,
                primitive_name="send_text",
            )
        return SendResult(
            "uncertain",
            error_code="native_send_result_unknown",
            error_message="native send_text returned no verifiable success",
            primitive_invoked=True,
            primitive_name="send_text",
        )

    def send_image(self, target: dict[str, Any], path: str) -> SendResult:
        if self.wework is None:
            return SendResult("not_performed", error_code="channel_not_started")
        try:
            with self._lock:
                self.wework.send_image(self._target_id(target), path)
        except Exception as exc:
            return SendResult(
                "uncertain",
                error_code="native_send_exception",
                error_message=str(exc)[:500],
                primitive_invoked=True,
                primitive_name="send_image",
            )
        return SendResult(
            "uncertain",
            error_code="native_send_result_unknown",
            error_message="send_image result is not verifiable",
            primitive_invoked=True,
            primitive_name="send_image",
        )

    def send_file(self, target: dict[str, Any], path: str) -> SendResult:
        if self.wework is None:
            return SendResult("not_performed", error_code="channel_not_started")
        try:
            with self._lock:
                result = self.wework.send_file(self._target_id(target), path)
        except Exception as exc:
            return SendResult(
                "uncertain",
                error_code="native_send_exception",
                error_message=str(exc)[:500],
                primitive_invoked=True,
                primitive_name="send_file",
            )
        if result is True or (isinstance(result, dict) and result.get("ok")):
            return SendResult(
                "performed",
                provider_reference="ntwork",
                primitive_invoked=True,
                primitive_name="send_file",
            )
        return SendResult(
            "uncertain",
            error_code="native_send_result_unknown",
            error_message="native send_file returned no verifiable success",
            primitive_invoked=True,
            primitive_name="send_file",
        )