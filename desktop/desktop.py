from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_NAME = "IM Relay 管理台"
MUTEX_NAME = "Global\\IMRelayDesktop"
SHOW_EVENT = "Local\\IMRelayShowWindow"
DEFAULT_PORT = 8010


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    try:
        print(line)
    except Exception:
        pass
    try:
        log_path = Path(__file__).resolve().parent / "desktop.log"
        if getattr(sys, "frozen", False):
            log_path = Path(sys.executable).resolve().parent / "desktop.log"
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except Exception:
        pass


def find_project_root() -> Path:
    env_root = os.environ.get("IMRELAY_ROOT")
    if env_root and (Path(env_root) / "server" / "app" / "main.py").exists():
        return Path(env_root)
    if getattr(sys, "frozen", False):
        start = Path(sys.executable).resolve().parent
    else:
        start = Path(__file__).resolve().parent
    for candidate in [start, *start.parents]:
        if (candidate / "server" / "app" / "main.py").exists():
            return candidate
    raise RuntimeError("project root not found (set IMRELAY_ROOT)")


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def server_python(root: Path) -> Path | None:
    override = os.environ.get("IMRELAY_SERVER_PYTHON")
    if override and Path(override).exists():
        return Path(override)
    candidate = root / "server" / ".venv" / "Scripts" / "python.exe"
    if candidate.exists():
        return candidate
    candidate = root / "server" / ".venv" / "bin" / "python"
    if candidate.exists():
        return candidate
    return None


class ServerProcess:
    def __init__(self, root: Path, port: int) -> None:
        self.root = root
        self.port = port
        self.process: subprocess.Popen | None = None

    def ensure(self, allow_start: bool = True) -> bool:
        if health(self.port):
            log(f"backend already running on :{self.port}")
            return True
        if not allow_start:
            return False
        python = server_python(self.root)
        if python is None:
            log("backend python not found; set IMRELAY_SERVER_PYTHON")
            return False
        data_dir = self.root / "server" / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        log_path = data_dir / "server.log"
        stream = log_path.open("a", encoding="utf-8")
        creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.process = subprocess.Popen(
            [str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(self.root / "server"),
            stdout=stream,
            stderr=subprocess.STDOUT,
            creationflags=creation,
        )
        log(f"backend starting pid={self.process.pid}")
        for _ in range(30):
            if health(self.port):
                log("backend ready")
                return True
            time.sleep(1)
        log("backend start timeout")
        return False

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is not None:
            return
        log("stopping backend")
        try:
            subprocess.run(
                ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
            )
        except Exception:
            try:
                self.process.terminate()
            except Exception:
                pass


def _signal_show() -> None:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenEventW(0x0002, False, SHOW_EVENT)
    if handle:
        kernel32.SetEvent(handle)
        kernel32.CloseHandle(handle)


def single_instance() -> bool:
    if sys.platform != "win32":
        return True
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    already = ctypes.windll.kernel32.GetLastError() == 183
    if already:
        _signal_show()
        return False
    return True


def watch_show_event(state: dict, on_show) -> None:
    if sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateEventW(None, False, False, SHOW_EVENT)
    if not handle:
        return
    try:
        while not state.get("quitting"):
            if kernel32.WaitForSingleObject(handle, 1000) == 0:
                on_show()
    finally:
        kernel32.CloseHandle(handle)


def icon_path() -> Path | None:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    candidate = base / "app.ico"
    return candidate if candidate.exists() else None


def run_window(url: str) -> None:
    import webview

    window = webview.create_window(
        APP_NAME,
        url,
        width=1280,
        height=860,
        min_size=(1024, 700),
        text_select=True,
        confirm_close=False,
    )
    state: dict = {"quitting": False, "icon": None, "hinted": False}

    def show_window(*_args) -> None:
        try:
            window.show()
            window.restore()
        except Exception:
            pass

    def quit_app(*_args) -> None:
        state["quitting"] = True
        icon = state.get("icon")
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        try:
            window.destroy()
        except Exception:
            pass

    def on_closing() -> bool:
        if state["quitting"]:
            return True
        window.hide()
        icon = state.get("icon")
        if icon is not None and not state["hinted"]:
            state["hinted"] = True
            try:
                icon.notify("已最小化到托盘，双击图标可重新打开", APP_NAME)
            except Exception:
                pass
        return False

    def tray_main() -> None:
        try:
            import pystray
            from PIL import Image
        except Exception as exc:
            log(f"tray unavailable, close will exit: {exc}")
            return
        path = icon_path()
        try:
            image = Image.open(path) if path else Image.new("RGBA", (64, 64), (16, 24, 40, 255))
        except Exception:
            image = Image.new("RGBA", (64, 64), (16, 24, 40, 255))
        menu = pystray.Menu(
            pystray.MenuItem("打开管理台", show_window, default=True),
            pystray.MenuItem("退出", quit_app),
        )
        icon = pystray.Icon("imrelay", image, APP_NAME, menu)
        state["icon"] = icon
        log("tray icon started")
        icon.run()

    window.events.closing += on_closing
    threading.Thread(
        target=watch_show_event, args=(state, show_window), daemon=True
    ).start()
    threading.Timer(1.2, show_window).start()
    webview.start(tray_main)


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=int(os.environ.get("IMRELAY_PORT", DEFAULT_PORT)))
    parser.add_argument("--no-start", action="store_true", help="不自动启动后端")
    parser.add_argument("--keep-server", action="store_true", help="关闭窗口后保留后端进程")
    parser.add_argument("--selftest", action="store_true", help="只验证后端可用，不打开窗口")
    args = parser.parse_args()

    if not single_instance():
        log("another instance is running")
        return 0

    root = find_project_root()
    log(f"project root: {root}")
    server = ServerProcess(root, args.port)
    started = server.ensure(allow_start=not args.no_start)
    if not started:
        log("backend unavailable")
        return 2

    if args.selftest:
        log("selftest ok")
        if not args.keep_server:
            server.stop()
        return 0

    try:
        run_window(f"http://127.0.0.1:{args.port}/")
    finally:
        if not args.keep_server:
            server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())