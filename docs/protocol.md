# 协议

所有 HTTP 接口使用 `Authorization: Bearer <token>`。Agent 与管理台使用不同令牌。

## 1. Agent 注册

`POST /v1/clients/register`

```json
{
  "agent_id": "agent-local",
  "client_id": "client-local",
  "account_id": "1688xxxx",
  "account_name": "张老师",
  "version": "0.1.0",
  "supported_actions": ["send_text", "send_file", "send_image"],
  "groups": [{ "conversation_id": "R:1086...", "group_name": "测试" }],
  "conversations": [
    { "conversation_id": "S:1_2", "conversation_type": "internal_contact", "conversation_name": "张扬", "sendable": true }
  ]
}
```

响应：

```json
{ "client_uid": "agent-local:client-local", "server_time": "2026-11-13T01:00:00Z" }
```

## 2. 目录同步

`POST /v1/directory/groups`、`POST /v1/directory/conversations`

```json
{ "client_uid": "agent-local:client-local", "items": [ { "conversation_id": "R:...", "group_name": "测试" } ] }
```

## 3. WebSocket

`GET /ws/agent?token=<agent_token>`（升级为 WebSocket）

客户端首帧：

```json
{ "type": "register", "agent_id": "agent-local", "client_id": "client-local", "account_id": "1688xxxx" }
```

服务端：

```json
{ "type": "register_ack", "delivery_mode": "durable_v1", "client_uid": "agent-local:client-local" }
```

后续消息：

| 方向 | 消息 | 说明 |
|---|---|---|
| Server → Agent | `{"type":"delivery_available"}` | 有新投递，去 claim |
| Server → Agent | `{"type":"delivery_updated","delivery_id":"..."}` | 状态变化 |
| Agent → Server | `{"type":"ping"}` → `{"type":"pong"}` | 心跳，同时刷新在线状态 |

## 4. 投递

### 4.1 入队（管理台 / 业务系统）

`POST /api/send`

```json
{
  "client_uid": "agent-local:client-local",
  "conversation_id": "R:10868021926897065",
  "conversation_type": "group",
  "action_type": "send_text",
  "content": "你好",
  "media_id": null,
  "at_user_ids": [],
  "at_all": false,
  "idempotency_key": ""
}
```

响应包含 `delivery_id`、`status`、`notified_connections`。

### 4.2 领取

`POST /v1/deliveries/claim`

```json
{ "client_uid": "agent-local:client-local", "owner_token": "随机串", "lease_seconds": 60, "supported_action_types": ["send_text"] }
```

返回 `{ "delivery": { ... } }` 或 `{ "delivery": null }`。`delivery.payload` 为完整动作：

```json
{
  "type": "send_text",
  "target": { "conversation_id": "R:...", "conversation_type": "group", "client_uid": "...", "agent_id": "...", "client_id": "...", "account_id": "..." },
  "content": "你好",
  "at_user_ids": [],
  "at_all": false
}
```

### 4.3 开始执行

`POST /v1/deliveries/{delivery_id}/start`

```json
{ "owner_token": "随机串", "payload_sha256": "<claim 返回的 payload_sha256>", "lease_seconds": 120 }
```

服务端校验哈希，返回 `attempt_id`。哈希不一致返回 409，防止执行被篡改的 payload。

### 4.4 续租

`POST /v1/deliveries/{delivery_id}/heartbeat`

```json
{ "owner_token": "随机串", "attempt_id": 1, "lease_seconds": 120 }
```

### 4.5 上报结果

`POST /v1/deliveries/{delivery_id}/ack`

```json
{
  "owner_token": "随机串",
  "attempt_id": 1,
  "outcome": "performed",
  "provider_reference": "ntwork",
  "error_code": "",
  "error_message": ""
}
```

`outcome` 取值：

| 值 | 含义 | 服务端状态 |
|---|---|---|
| `performed` | 已确认写入 | `completed` |
| `not_performed` | 明确未写入 | `failed` |
| `uncertain` | 无法确认（不可逆动作） | `failed`，不自动重试 |
| `retryable_before_write` | 明确可安全重试 | 回到 `pending` |

### 4.6 查询

- `GET /v1/deliveries/{id}?include_payload=true`（Agent）
- `GET /api/deliveries?status=&client_uid=&limit=`（管理台）
- `POST /api/deliveries/{id}/retry`（管理台手动重试）

## 5. 媒体

- `POST /v1/media`（multipart：`file`、`client_uid`、`kind=image|file`）→ `{ media_id, filename, size, sha256 }`
- `GET /v1/media/{media_id}` 下载
- 发送图片/文件时，`payload.media_id` 指向已上传媒体，Agent 先下载到本地再调用原生接口。

## 6. 管理台 API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/login` | `{ "token": "..." }` 校验管理令牌 |
| GET | `/api/overview` | 投递统计、客户端在线数、会话数 |
| GET | `/api/clients` | 客户端列表（含在线状态、支持动作） |
| GET | `/api/conversations` | 会话目录（可按客户端/类型过滤） |
| GET | `/api/deliveries` | 投递列表（可按状态/客户端过滤） |
| POST | `/api/send` | 入队并唤醒 Agent |
| POST | `/api/deliveries/{id}/retry` | 失败重试 |

## 7. 入站消息与指令

`POST /v1/inbound`（Agent 令牌）

```json
{
  "client_uid": "agent-local:client-local",
  "conversation_id": "R:10868021926897065",
  "conversation_type": "group",
  "sender_id": "1688xxxx",
  "sender_name": "张三",
  "content": "任务 查询 未完成",
  "message_type": "text",
  "message_id": "msg-123"
}
```

- 所有消息都会落库（`inbound_messages`）。
- 以 `任务` / `#任务` 开头的文本会触发指令，调用任务系统并把回复入队回原会话。
- 指令：`查询`、`完成`、`进度`、`新增`、`统计`、`帮助`。

管理台：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/inbound?limit=` | 入站消息列表与处理结果 |
| POST | `/api/inbound/simulate` | 模拟一条入站消息（联调用） |

## 8. 设置与 Agent 控制

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/settings/agent` | 读取 `agent/config.yaml` 与运行状态 |
| PUT | `/api/settings/agent` | 保存配置（合并写入 YAML） |
| GET | `/api/agent/status` | 进程状态（自动发现已在运行的 Agent） |
| POST | `/api/agent/start` / `stop` / `restart` | 启停本地 Agent |
| GET | `/api/agent/logs?lines=` | 查看 Agent 日志 |
| GET | `/api/settings/taskbot` | 检测任务系统连通性 |

## 9. 错误码

| HTTP | detail | 说明 |
|---|---|---|
| 401 | `missing_bearer_token` | 未带令牌 |
| 403 | `invalid_agent_token` / `invalid_admin_token` | 令牌错误 |
| 404 | `delivery_not_found` / `client_not_found` | 对象不存在 |
| 409 | `payload_sha256_mismatch` | 载荷被篡改 |
| 409 | `delivery_owner_mismatch` / `attempt_mismatch` | 租约归属不符 |
| 409 | `invalid_state_*` | 状态机非法迁移 |
| 413 | `media_too_large` | 媒体超限 |