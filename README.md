# IM Relay

自托管的 IM 消息中继系统，采用「客户端本地执行 + 云端持久投递」架构：

```
管理台 / 业务系统  ──HTTP──▶  Relay Server  ◀──WebSocket──▶  本地 Agent  ──hook──▶  IM 客户端
                                   │                              │
                               SQLite 投递日志               通道适配层（mock / wework）
```

- **Relay Server**：FastAPI + SQLite，负责客户端注册、目录快照、投递队列（claim/start/heartbeat/ack）、媒体存储与管理 API。
- **Agent**：本地进程，连接 Relay，按任务执行原生收发；通道可插拔（`mock` 开箱即用，`wework` 走 NTWork hook）。
- **Web**：Vue3 + Element Plus 管理台，覆盖客户端、会话、投递、发送。

## 目录

```
im-relay/
├── server/          FastAPI 服务 + 测试
├── agent/           本地 Agent（channels: mock / wework）
├── web/             Vue3 管理台
├── docs/            架构与协议
└── deploy/          systemd / nssm 示例
```

## 快速开始

### 1. 后端

```powershell
cd D:\projects\im-relay\server
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

默认令牌：

| 用途 | 变量 | 默认值 |
|---|---|---|
| Agent | `IM_RELAY_AGENT_TOKEN` | `dev-agent-token` |
| 管理台 | `IM_RELAY_ADMIN_TOKEN` | `dev-admin-token` |

### 2. Agent（先用 mock 通道验证闭环）

```powershell
cd D:\projects\im-relay\agent
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m agent.main --config config.yaml
```

`config.yaml` 中 `channel.type: mock` 时不需要任何 IM 客户端，发送会写入 `agent/data/mock_outbox.jsonl`。

切换真实通道：

```yaml
channel:
  type: wework
  wework:
    install_path: "C:\\WXWork\\WXWork.exe"
    version: "4.0.8.6027"
```

**必须使用 Python 3.10 环境**（NTWork 的 `wcprobe` 是 `cp310` 扩展）：

```powershell
cd D:\projects\im-relay\agent
python -m virtualenv --python="C:\Users\zycbs\AppData\Local\YunshuChat\versions\0365f794cfbe35db\runtime\python\python.exe" .venv310
.\.venv310\Scripts\pip install -r requirements.txt pyee
# 复制 ntwork 包到 .venv310\Lib\site-packages\ntwork
```

后端会自动优先使用 `agent\.venv310`，其次 `.venv`。

启动顺序：先登录企业微信 → 再启动 Agent。首次接管后目录可能为空，等待 1–2 分钟客户端数据加载完，重启一次 Agent 即可。

同一企业微信账号**只能被一个 NTWork 客户端接管**；不要同时运行 YunshuChat 的 worker，否则会互相抢占。

### 3. 管理台

```powershell
cd D:\projects\im-relay\web
npm install
npm run dev      # http://127.0.0.1:5173
```

生产构建后由后端直接托管：

```powershell
npm run build    # 生成 web/dist，访问 http://127.0.0.1:8010/
```

## 关键设计

- **先落盘再执行**：投递入库后才唤醒 Agent，断线/重启不丢任务。
- **租约 + 心跳**：claim 后带 `lease_expires_at`，超时可被重新领取；执行中定时续租。
- **幂等**：`idempotency_key` 唯一，重复提交返回同一投递。
- **三态结果**：`performed / not_performed / uncertain`，不可逆动作无法验证时记 uncertain，不自动重放。
- **通道可插拔**：新增 IM 只需实现 `agent/agent/channels/base.py` 的接口。

## Windows 桌面版

管理台已打包为桌面程序，双击即可运行，无需浏览器：

```
desktop\dist\IMRelay\IMRelay.exe
```

首次启动会自动拉起后端，关闭窗口时一并停止（`--keep-server` 可保留）。桌面已创建快捷方式「IM Relay 管理台」。详见 `desktop/README.md`。

重新打包：

```powershell
cd D:\projects\im-relay\desktop
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

## 管理台功能

| 页面 | 作用 |
|---|---|
| 概览 | 投递统计、客户端在线数 |
| 客户端 | 在线状态、支持动作、设为当前客户端 |
| 会话目录 | 群/联系人列表（按客户端过滤） |
| 投递记录 | 状态流转、载荷详情、失败重试 |
| 发送消息 | 文本/图片/文件，支持幂等键 |
| 入站消息 | 企微上行消息与指令处理结果，可模拟指令 |
| 对接设置 | 服务地址/令牌、客户端身份、通道类型、企微路径，Agent 启停与日志 |

「对接设置」保存后写入 `agent/config.yaml`，点“重启 Agent”即可生效，无需登录服务器改文件。

## 对接现有任务系统（TaskBot）

已在 TaskBot 侧新增 `bot/relay_bridge.py`，并在 `bot/dispatch.py` 的日报、逾期提醒、统计、明细推送里接入。

**任务系统 → 企业微信群**：日报/提醒生成后自动调用 Relay `/api/send`，目标群默认取该客户端下全部可发送群，可用环境变量限定：

```powershell
RELAY_BASE_URL=http://127.0.0.1:8010
RELAY_ADMIN_TOKEN=dev-admin-token
RELAY_CLIENT_UID=agent-local:client-local
RELAY_GROUP_IDS=R:xxx,R:yyy   # 留空=全部群
RELAY_ENABLED=true
```

**企业微信 → 任务系统**：指令体系与飞书完全一致（同一套 `bot.parser` + `handle_command`）。

触发规则：

- **群聊：必须 @机器人账号**（如 `@张老师`），未 @ 的消息只落库、不执行；
- **单聊：直接发送即触发**。

可用指令（与飞书相同）：

```
填报任务（按字段：来源 / 任务 / 时限 / 责任人）
列表  |  全部
完成 <编号>           进展 <编号> <内容>
详情 <编号>           取消 <编号>
补充 <编号> <字段> <内容>
报告                  （图片通报）
统计                  （统计图片）
下载明细              （Excel 文件）
帮助
```

TaskBot 是 Windows 服务，改完代码需重启服务生效（需管理员）：

```powershell
net stop TaskBot
net start TaskBot
```

## 风险提示

`wework` 通道依赖客户端注入（NTWork），受企业微信版本更新影响，可能违反 IM 软件协议并存在账号风险。生产使用前应评估合规性，或改用官方开放接口（自建应用、群机器人）实现同等能力。

## 文档

- `docs/architecture.md`：分层、状态机、部署形态
- `docs/protocol.md`：HTTP / WebSocket 协议细节
