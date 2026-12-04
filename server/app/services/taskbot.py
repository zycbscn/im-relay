from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

TASKBOT_BASE = os.environ.get("IM_RELAY_TASKBOT_BASE", "http://localhost:8002").rstrip("/")
TASKBOT_TIMEOUT = float(os.environ.get("IM_RELAY_TASKBOT_TIMEOUT", "10"))
TASKBOT_DIR = Path(
    os.environ.get(
        "IM_RELAY_TASKBOT_DIR",
        r"C:\Users\zycbs\Documents\Zhanlu\2026-08-28\a6ply4jdaf",
    )
)
TASKBOT_PYTHON = Path(
    os.environ.get("IM_RELAY_TASKBOT_PYTHON", TASKBOT_DIR / ".venv" / "Scripts" / "python.exe")
)

PREFIXES = ("#任务", "＃任务", "#task", "任务")
HELP_TEXT = """【任务助手】
任务 查询 [未完成|全部|已完成]
任务 完成 <编号>
任务 进度 <编号> <内容>
任务 新增 <标题> [截止 2026-11-20]
任务 通报          （图片，同飞书日报样式）
任务 提醒          （图片，逾期提醒）
任务 统计 [2026-11]  （图片，统计报表）
任务 统计文字 [2026-11]（文字统计）
任务 帮助"""


@dataclass
class CommandResult:
    command: str
    reply: str
    error: str = ""
    image: bytes | None = None
    image_name: str = ""
    file: bytes | None = None
    file_name: str = ""
    followup_image: bytes | None = None
    followup_name: str = ""
    at_names: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.error


def _client() -> httpx.Client:
    return httpx.Client(base_url=TASKBOT_BASE, timeout=TASKBOT_TIMEOUT)


def _field(task: dict[str, Any], *names: str) -> str:
    for name in names:
        value = task.get(name)
        if value not in (None, ""):
            return str(value)
    return ""


def _task_line(index: int, task: dict[str, Any]) -> str:
    number = _field(task, "id")
    code = _field(task, "task_code")
    title = _field(task, "title", "任务内容")[:60]
    assignee = _field(task, "assignee", "负责人", "责任人", "cf_1")
    due = _field(task, "due_date", "截止日期")
    progress = _field(task, "progress_count")
    parts = [f"{index}. [{number or code}] {title}"]
    if assignee:
        parts.append(f"责任人:{assignee}")
    if due:
        parts.append(f"截止:{due}")
    if progress and progress != "0":
        parts.append(f"进展:{progress}条")
    return " ".join(parts)


def parse_command(text: str) -> tuple[str, str] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    for prefix in PREFIXES:
        if raw.startswith(prefix):
            rest = raw[len(prefix):].strip(" :：,，")
            if not rest:
                return ("help", "")
            parts = rest.split(maxsplit=1)
            return (parts[0].lower(), parts[1].strip() if len(parts) > 1 else "")
    return None


def list_tasks(status: str = "pending", limit: int = 10) -> str:
    with _client() as client:
        response = client.get("/api/tasks", params={"status": status})
        response.raise_for_status()
        tasks = response.json()
    if not tasks:
        return "当前没有" + ("未完成" if status == "pending" else "") + "任务。"
    lines = [f"【任务清单】共 {len(tasks)} 条，显示前 {min(limit, len(tasks))} 条"]
    for index, task in enumerate(tasks[:limit], start=1):
        lines.append(_task_line(index, task))
    return "\n".join(lines)


def _resolve_task_id(identifier: str) -> tuple[int | None, str]:
    with _client() as client:
        response = client.get("/api/tasks", params={"status": "all"})
        response.raise_for_status()
        tasks = response.json()
    key = identifier.strip()
    for task in tasks:
        if str(task.get("id")) == key or str(task.get("task_code")) == key:
            return int(task["_id"]), _field(task, "title", "任务内容")
    for task in tasks:
        code = str(task.get("task_code") or "")
        if code and code.endswith(key):
            return int(task["_id"]), _field(task, "title", "任务内容")
    return None, ""


def mark_done(identifier: str) -> str:
    task_id, title = _resolve_task_id(identifier)
    if task_id is None:
        return f"未找到编号为 {identifier} 的任务。"
    with _client() as client:
        response = client.post(f"/api/tasks/{task_id}/done")
        response.raise_for_status()
    return f"已完成：{title or identifier}"


def add_progress(identifier: str, content: str) -> str:
    if not content.strip():
        return "请在编号后补充进展内容，例如：任务 进度 3 已上门核查"
    task_id, title = _resolve_task_id(identifier)
    if task_id is None:
        return f"未找到编号为 {identifier} 的任务。"
    with _client() as client:
        response = client.post(
            f"/api/tasks/{task_id}/progress", json={"content": content.strip()}
        )
        response.raise_for_status()
    return f"已记录进展：{title or identifier}\n{content.strip()}"


def create_task(text: str) -> str:
    body = text.strip()
    if not body:
        return "请提供任务标题，例如：任务 新增 核查校园餐台账 截止 2026-11-20"
    due = ""
    match = re.search(r"(截止|截至)\s*(\d{4}-\d{1,2}-\d{1,2})", body)
    if match:
        due = match.group(2)
        body = (body[: match.start()] + body[match.end():]).strip()
    payload: dict[str, Any] = {"title": body, "source": "企业微信", "category": ""}
    if due:
        parts = due.split("-")
        payload["due_date"] = f"{parts[0]}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    with _client() as client:
        response = client.post("/api/tasks", json=payload)
        if response.status_code >= 400:
            return f"新增失败：{response.text[:200]}"
        created = response.json()
    return f"已新增：#{created.get('id')} {created.get('title')}（编号 {created.get('task_code')}）"


def _render_locally(kind: str, month: str = "") -> tuple[bytes, str] | None:
    script = TASKBOT_DIR / "tools" / "render_image.py"
    if not TASKBOT_PYTHON.exists() or not script.exists():
        return None
    with tempfile.TemporaryDirectory(prefix="taskbot-render-") as tmp:
        target = Path(tmp) / "out.png"
        command = [str(TASKBOT_PYTHON), str(script), kind, "--out", str(target)]
        if month:
            command.extend(["--month", month])
        try:
            result = subprocess.run(
                command,
                cwd=str(TASKBOT_DIR),
                capture_output=True,
                timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0 or not target.exists():
            return None
        return target.read_bytes(), f"{kind}.png"


_IMAGE_CACHE: dict[str, tuple[bytes, str]] = {}


def _cache_key(kind: str, month: str) -> str:
    from datetime import datetime

    return f"{kind}:{month}:{datetime.now().strftime('%Y%m%d%H%M')}"


def fetch_image(kind: str = "report", month: str = "") -> tuple[bytes, str] | None:
    cached = _IMAGE_CACHE.get(_cache_key(kind, month))
    if cached is not None:
        return cached
    try:
        with _client() as client:
            params: dict[str, str] = {"kind": kind}
            if month:
                params["month"] = month
            response = client.get("/api/report/image", params=params)
            if response.status_code == 200 and response.content[:4] == b"\x89PNG":
                result = (response.content, f"{kind}.png")
                _IMAGE_CACHE.clear()
                _IMAGE_CACHE[_cache_key(kind, month)] = result
                return result
    except httpx.HTTPError:
        pass
    result = _render_locally(kind, month)
    if result is not None:
        _IMAGE_CACHE.clear()
        _IMAGE_CACHE[_cache_key(kind, month)] = result
    return result


def statistics_text(month: str = "") -> str:
    with _client() as client:
        params = {"month": month} if month else {}
        response = client.get("/api/statistics", params=params)
        response.raise_for_status()
        data = response.json()
    rows = data if isinstance(data, list) else data.get("rows") or data.get("items") or []
    if not rows:
        return "暂无统计数据。"
    lines = ["【任务统计】"]
    for row in rows[:15]:
        if isinstance(row, dict):
            name = row.get("assignee") or row.get("name") or row.get("责任人") or ""
            total = row.get("total") or row.get("下达任务数") or 0
            done = row.get("done") or row.get("完成数") or 0
            overdue = row.get("overdue") or row.get("逾期完成数") or 0
            lines.append(f"{name}：下达 {total} / 完成 {done} / 逾期完成 {overdue}")
    return "\n".join(lines)


def _run_command_script(text: str, sender: str = "", team_code: str = "default") -> dict[str, Any] | None:
    script = TASKBOT_DIR / "tools" / "handle_command.py"
    if not TASKBOT_PYTHON.exists() or not script.exists():
        return None
    with tempfile.TemporaryDirectory(prefix="taskbot-cmd-") as tmp:
        in_path = Path(tmp) / "in.txt"
        out_path = Path(tmp) / "out.json"
        in_path.write_text(text, encoding="utf-8")
        command = [
            str(TASKBOT_PYTHON),
            str(script),
            "--in",
            str(in_path),
            "--out",
            str(out_path),
        ]
        if sender:
            command.extend(["--sender", sender])
        if team_code:
            command.extend(["--team", team_code])
        try:
            completed = subprocess.run(
                command,
                cwd=str(TASKBOT_DIR),
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if completed.returncode != 0 or not out_path.exists():
            return None
        import json as _json

        try:
            return _json.loads(out_path.read_text(encoding="utf-8"))
        except ValueError:
            return None


def handle_command(
    text: str, sender: str = "", team_code: str = "default"
) -> CommandResult:
    payload = _run_command_script(text, sender, team_code)
    if payload is None:
        return CommandResult("", "任务系统暂不可用，请稍后重试。", "taskbot_unavailable")
    action = str(payload.get("action") or "")
    reply = str(payload.get("reply") or "")
    image_bytes: bytes | None = None
    image_name = ""
    image_path = str(payload.get("image") or "")
    if image_path:
        try:
            image_bytes = Path(image_path).read_bytes()
            image_name = str(payload.get("filename") or "report.png")
        except OSError:
            image_bytes = None
    file_bytes: bytes | None = None
    file_name = ""
    file_path = str(payload.get("file") or "")
    if file_path:
        try:
            file_bytes = Path(file_path).read_bytes()
            file_name = str(payload.get("filename") or "export.xlsx")
        except OSError:
            file_bytes = None
    followup_bytes: bytes | None = None
    followup_name = ""
    followup_path = str(payload.get("followup_image") or "")
    if followup_path:
        try:
            followup_bytes = Path(followup_path).read_bytes()
            followup_name = str(payload.get("followup_name") or "report.png")
        except OSError:
            followup_bytes = None
    if not reply and not image_bytes and not file_bytes:
        reply = "已处理。"
    return CommandResult(
        action,
        reply,
        "",
        image=image_bytes,
        image_name=image_name,
        file=file_bytes,
        file_name=file_name,
        followup_image=followup_bytes,
        followup_name=followup_name,
        at_names=[
            str(name).strip()
            for name in (payload.get("at_names") or [])
            if str(name).strip()
        ],
    )


def _legacy_handle_command(text: str) -> CommandResult:
    parsed = parse_command(text)
    if parsed is None:
        return CommandResult("", "")
    command, args = parsed
    if command in ("帮助", "help", "?", "？"):
        return CommandResult("help", HELP_TEXT)
    try:
        if command in ("查询", "list", "ls"):
            status = "all"
            if "未完成" in args or "待办" in args:
                status = "pending"
            elif "已完成" in args:
                status = "done"
            return CommandResult("list", list_tasks(status))
        if command in ("完成", "done"):
            if not args:
                return CommandResult("done", "请提供任务编号，例如：任务 完成 3", "missing_id")
            return CommandResult("done", mark_done(args.split()[0]))
        if command in ("进度", "progress"):
            parts = args.split(maxsplit=1)
            if len(parts) < 2:
                return CommandResult("progress", "格式：任务 进度 <编号> <内容>", "missing_args")
            return CommandResult("progress", add_progress(parts[0], parts[1]))
        if command in ("新增", "add", "new"):
            return CommandResult("create", create_task(args))
        if command in ("统计", "stats"):
            image = fetch_image("statistics", args.strip())
            if image is not None:
                return CommandResult("stats", "统计报表", image=image[0], image_name=image[1])
            return CommandResult("stats", statistics_text(args.strip()))
        if command in ("统计文字", "statstext"):
            return CommandResult("stats", statistics_text(args.strip()))
        if command in ("通报", "report", "日报"):
            image = fetch_image("report")
            if image is None:
                return CommandResult("report", "通报图片生成失败，请稍后重试。", "image_failed")
            return CommandResult("report", "任务通报", image=image[0], image_name=image[1])
        if command in ("提醒", "remind"):
            image = fetch_image("remind")
            if image is None:
                return CommandResult("remind", "提醒图片生成失败，请稍后重试。", "image_failed")
            return CommandResult("remind", "逾期提醒", image=image[0], image_name=image[1])
        if command in ("统计图", "statsimg"):
            image = fetch_image("statistics", args.strip())
            if image is None:
                return CommandResult("statsimg", "统计图片生成失败，请稍后重试。", "image_failed")
            return CommandResult("statsimg", "统计报表", image=image[0], image_name=image[1])
        return CommandResult(command, f"未知指令：{command}\n{HELP_TEXT}", "unknown_command")
    except httpx.HTTPError as exc:
        return CommandResult(command, f"任务系统暂不可用：{exc}", "taskbot_unavailable")
    except Exception as exc:
        return CommandResult(command, f"处理失败：{exc}", "internal_error")