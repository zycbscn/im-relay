<template>
  <div>
    <div class="page-card">
      <div class="toolbar">
        <strong>对接参数</strong>
        <el-tag :type="agent.running ? 'success' : 'info'" size="small">
          Agent {{ agent.running ? `运行中 (PID ${agent.pid})` : "未运行" }}
        </el-tag>
        <span class="muted">{{ agent.config_path }}</span>
      </div>

      <el-form label-width="150px" style="max-width: 760px" v-loading="loading">
        <el-divider content-position="left">Relay 服务</el-divider>
        <el-form-item label="服务地址">
          <el-input v-model="form.server.base_url" placeholder="http://127.0.0.1:8010" />
        </el-form-item>
        <el-form-item label="Agent 令牌">
          <el-input v-model="form.server.token" type="password" show-password />
        </el-form-item>

        <el-divider content-position="left">客户端身份</el-divider>
        <el-form-item label="agent_id">
          <el-input v-model="form.identity.agent_id" />
        </el-form-item>
        <el-form-item label="client_id">
          <el-input v-model="form.identity.client_id" />
        </el-form-item>
        <el-form-item label="account_id">
          <el-input v-model="form.identity.account_id" placeholder="企业微信账号 ID，可留空" />
        </el-form-item>

        <el-divider content-position="left">消息通道</el-divider>
        <el-form-item label="通道类型">
          <el-radio-group v-model="form.channel.type">
            <el-radio-button value="mock">Mock（联调用）</el-radio-button>
            <el-radio-button value="wework">企业微信 Hook</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <template v-if="form.channel.type === 'wework'">
          <el-form-item label="企微安装路径">
            <el-input v-model="form.channel.wework.install_path" placeholder="C:\WXWork\WXWork.exe" />
          </el-form-item>
          <el-form-item label="企微版本">
            <el-input v-model="form.channel.wework.version" placeholder="4.0.8.6027" />
          </el-form-item>
          <el-form-item label="智能接管">
            <el-switch v-model="form.channel.wework.smart" />
            <span class="muted" style="margin-left: 10px">已登录的客户端直接接管，不新开实例</span>
          </el-form-item>
        </template>

        <el-divider content-position="left">运行参数</el-divider>
        <el-form-item label="领取间隔（秒）">
          <el-input-number v-model="form.claim_interval" :min="1" :max="60" />
        </el-form-item>
        <el-form-item label="心跳间隔（秒）">
          <el-input-number v-model="form.heartbeat_seconds" :min="5" :max="120" />
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存配置</el-button>
          <el-button :disabled="!saved" @click="restartAgent">重启 Agent 生效</el-button>
        </el-form-item>
      </el-form>
    </div>

    <div class="page-card" style="margin-top: 16px">
      <div class="toolbar">
        <strong>Agent 控制</strong>
        <el-button size="small" type="success" :disabled="agent.running" @click="startAgent">启动</el-button>
        <el-button size="small" type="warning" :disabled="!agent.running" @click="stopAgent">停止</el-button>
        <el-button size="small" @click="restartAgent">重启</el-button>
        <el-button size="small" text type="primary" @click="loadLogs">查看日志</el-button>
        <el-button size="small" text @click="checkTaskbot">检测任务系统</el-button>
      </div>
      <el-alert v-if="taskbot" :type="taskbot.available ? 'success' : 'error'" :closable="false">
        任务系统 {{ taskbot.base_url }}：{{ taskbot.available ? "连接正常" : taskbot.detail }}
      </el-alert>
    </div>

    <el-drawer v-model="logDrawer" title="Agent 日志" size="55%">
      <pre class="log">{{ logContent || "（暂无日志）" }}</pre>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import api from "../api";

const loading = ref(false);
const saving = ref(false);
const saved = ref(false);
const logDrawer = ref(false);
const logContent = ref("");
const taskbot = ref<any>(null);
const agent = ref<any>({ running: false, pid: 0, config_path: "" });

const form = reactive<any>({
  server: { base_url: "http://127.0.0.1:8010", token: "dev-agent-token" },
  identity: { agent_id: "agent-local", client_id: "client-local", account_id: "" },
  channel: { type: "mock", wework: { install_path: "C:\\WXWork\\WXWork.exe", version: "4.0.8.6027", smart: true } },
  claim_interval: 2,
  heartbeat_seconds: 30
});

function applyConfig(config: any) {
  form.server.base_url = config.server?.base_url ?? form.server.base_url;
  form.server.token = config.server?.token ?? form.server.token;
  form.identity.agent_id = config.identity?.agent_id ?? form.identity.agent_id;
  form.identity.client_id = config.identity?.client_id ?? form.identity.client_id;
  form.identity.account_id = config.identity?.account_id ?? form.identity.account_id;
  form.channel.type = config.channel?.type ?? "mock";
  form.channel.wework.install_path = config.channel?.wework?.install_path ?? form.channel.wework.install_path;
  form.channel.wework.version = config.channel?.wework?.version ?? form.channel.wework.version;
  form.channel.wework.smart = config.channel?.wework?.smart ?? true;
  form.claim_interval = config.claim_interval ?? 2;
  form.heartbeat_seconds = config.heartbeat_seconds ?? 30;
}

async function load() {
  loading.value = true;
  try {
    const { data } = await api.get("/api/settings/agent");
    applyConfig(data.config);
    agent.value = data.status;
  } finally {
    loading.value = false;
  }
}

async function save() {
  saving.value = true;
  try {
    const payload = {
      server: form.server,
      identity: form.identity,
      channel: form.channel,
      claim_interval: form.claim_interval,
      heartbeat_seconds: form.heartbeat_seconds
    };
    const { data } = await api.put("/api/settings/agent", payload);
    applyConfig(data.config);
    agent.value = data.status;
    saved.value = true;
    ElMessage.success("配置已保存，重启 Agent 后生效");
  } catch {
    ElMessage.error("保存失败");
  } finally {
    saving.value = false;
  }
}

async function startAgent() {
  const { data } = await api.post("/api/agent/start");
  agent.value = data;
  ElMessage.success("Agent 已启动");
}

async function stopAgent() {
  const { data } = await api.post("/api/agent/stop");
  agent.value = data;
  ElMessage.success("Agent 已停止");
}

async function restartAgent() {
  const { data } = await api.post("/api/agent/restart");
  agent.value = data;
  ElMessage.success("Agent 已重启");
}

async function loadLogs() {
  const { data } = await api.get("/api/agent/logs", { params: { lines: 300 } });
  logContent.value = data.content;
  logDrawer.value = true;
}

async function checkTaskbot() {
  const { data } = await api.get("/api/settings/taskbot");
  taskbot.value = data;
}

let timer: number | undefined;

onMounted(async () => {
  await load();
  timer = window.setInterval(async () => {
    try {
      const { data } = await api.get("/api/agent/status");
      agent.value = data;
    } catch {
      /* ignore */
    }
  }, 5000);
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
});
</script>

<style scoped>
.log {
  background: #101828;
  color: #d1fadf;
  padding: 14px;
  border-radius: 8px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>