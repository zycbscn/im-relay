# IM Relay 桌面版

把管理台打包成 Windows 程序，双击运行，无需浏览器和命令行。

## 产物

```
desktop\dist\IMRelay\IMRelay.exe   （onedir，整目录约 22MB）
```

分发时复制整个 `IMRelay` 文件夹，不要只拷 exe。

## 行为

启动时：

1. 检查 `127.0.0.1:8010/health`
2. 未运行则用 `server\.venv\Scripts\python.exe` 启动后端（隐藏窗口，日志写 `server\data\server.log`）
3. 打开 1280×860 窗口加载管理台
4. 关闭窗口时：若后端是本程序启动的，会一并停止；`--keep-server` 可保留

## 参数

| 参数 | 说明 |
|---|---|
| `--port 8010` | 后端端口 |
| `--no-start` | 不自动启动后端（后端需已在运行） |
| `--keep-server` | 关闭窗口后保留后端 |
| `--selftest` | 只检查后端可用性并写日志，不打开窗口 |

示例：

```powershell
.\IMRelay.exe --keep-server
```

## 定位规则

程序从自身目录逐级向上查找含 `server\app\main.py` 的项目根。若把 exe 移到别处，需要设置环境变量：

```powershell
set IMRELAY_ROOT=D:\projects\im-relay
set IMRELAY_SERVER_PYTHON=D:\projects\im-relay\server\.venv\Scripts\python.exe
```

## 重新打包

```powershell
cd D:\projects\im-relay\desktop
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

依赖：`pywebview 5.3.2`、`pyinstaller 6.11.1`、系统 WebView2 Runtime（Win11 自带）。

## 日志

- 桌面壳：`desktop\desktop.log`（打包版在 exe 同目录 `desktop.log`）
- 后端：`server\data\server.log`
- Agent：`agent\data\agent.log`