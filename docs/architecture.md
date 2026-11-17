# 架构

## 分层

| 层 | 组件 | 职责 |
|---|---|---|
| 接入层 | `server/app/routers/admin.py` | 管理台 API：登录、概览、目录、投递、发送、重试 |
| 通道层 | `server/app/routers/agent.py`、`ws.py` | Agent 注册、目录上报、投递 claim/start/heartbeat/ack、WebSocket 唤醒 |
| 领域层 | `server/app/services/delivery.py` | 投递状态机、租约、幂等、序列化 |
| 存储层 | `server/app/models.py` | clients / conversations / deliveries / attempts / media / audit_logs |
| 执行层 | `agent/agent/runner.py` | 领取任务、执行原生动作、上报三态结果 |
| 适配层 | `agent/agent/channels/*` | mock / wework 通道实现 |
| 展示层 | `web/src` | 管理台 |

## 投递状态机

```
pending ──claim──▶ claimed ──start──▶ executing
   ▲                  │                  │
   │                  │ heartbeat(续租)   │
   └─retryable_before_write──┐            │
                             │            ▼
                        ack(outcome) ──▶ completed | failed
```

- `pending`：已入库，等待任意 Agent 领取。
- `claimed`：已被某 Agent 领取，持 `owner_token` 与租约；租约过期可被重新领取。
- `executing`：已 `start`，Agent 在跑，定时 `heartbeat` 续租。
- 终态：`completed`（performed）或 `failed`（not_performed / uncertain）。
- `retryable_before_write`：明确“尚未写入”的安全失败，回到 `pending`。

## 为什么区分 uncertain

IM 发送是**不可逆**动作。进程崩溃、网络中断、原生返回不可解析时，无法判断消息是否已发出。此时记 `uncertain` 并停止自动重试，交人工判断，避免重复打扰用户。

## 目录快照

Agent 启动时与定期上报 `groups` / `conversations`，服务端存为可查询目录。发送前管理台按目录选择目标，避免手写会话 ID 出错。

## 部署形态

1. **单机**：Relay + Agent + Web 同一台机器，`127.0.0.1` 互通。
2. **分离**：Relay 部署在服务器（HTTPS + WSS），Agent 运行在挂 IM 客户端的 Windows 机器，出站直连。
3. **多 Agent**：同一 Relay 可接多台客户端，按 `client_uid` 路由；投递按 `client_uid` 隔离。

## 扩展点

- 新通道：实现 `ChannelAdapter`（start/stop/directory/send_*）。
- 新动作：在 `send_*` 与 `runner._execute` 中扩展，服务端 `action_type` 透传。
- 鉴权：当前为静态 Token，可替换为 OAuth/JWT；接口已集中在 `security.py`。
- 存储：SQLite 可切换 PostgreSQL（`IM_RELAY_DB_URL`）。