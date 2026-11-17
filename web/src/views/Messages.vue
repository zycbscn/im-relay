<template>
  <div class="page-card">
    <div class="toolbar">
      <strong>入站消息</strong>
      <el-button size="small" @click="load">刷新</el-button>
      <el-button size="small" type="primary" @click="simulate">模拟一条指令</el-button>
      <span class="muted">群内 @机器人 发送「任务 查询」等指令可直接操作任务</span>
    </div>

    <el-table :data="items" size="small" v-loading="loading">
      <el-table-column prop="created_at" label="时间" width="180" />
      <el-table-column prop="sender_name" label="发送人" width="120" />
      <el-table-column prop="content" label="内容" min-width="240" show-overflow-tooltip />
      <el-table-column prop="command" label="指令" width="100" />
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="row.handled ? 'success' : row.error ? 'danger' : 'info'" size="small">
            {{ row.handled ? "已处理" : row.error ? "失败" : "已记录" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="reply" label="回复" min-width="260" show-overflow-tooltip />
    </el-table>

    <el-dialog v-model="dialog" title="模拟入站指令" width="520px">
      <el-form label-width="90px">
        <el-form-item label="客户端">
          <el-select v-model="sim.client_uid" style="width: 100%">
            <el-option v-for="item in clients" :key="item.client_uid" :label="item.client_uid" :value="item.client_uid" />
          </el-select>
        </el-form-item>
        <el-form-item label="会话 ID">
          <el-input v-model="sim.conversation_id" placeholder="R:mock-group-1" />
        </el-form-item>
        <el-form-item label="发送人">
          <el-input v-model="sim.sender_name" placeholder="模拟张三" />
        </el-form-item>
        <el-form-item label="内容">
          <el-input v-model="sim.content" type="textarea" :rows="3" placeholder="任务 查询" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" @click="submitSimulate">发送</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import api from "../api";

const items = ref<any[]>([]);
const clients = ref<any[]>([]);
const loading = ref(false);
const dialog = ref(false);
const sim = reactive({
  client_uid: "",
  conversation_id: "R:mock-group-1",
  conversation_type: "group",
  sender_id: "sim-user",
  sender_name: "模拟张三",
  content: "任务 查询",
  message_type: "text",
  message_id: ""
});

async function load() {
  loading.value = true;
  try {
    const { data } = await api.get("/api/inbound", { params: { limit: 100 } });
    items.value = data.items;
  } finally {
    loading.value = false;
  }
}

async function simulate() {
  if (!clients.value.length) {
    const { data } = await api.get("/api/clients");
    clients.value = data.items;
    sim.client_uid = clients.value[0]?.client_uid ?? "";
  }
  sim.message_id = `sim-${Date.now()}`;
  dialog.value = true;
}

async function submitSimulate() {
  try {
    const { data } = await api.post("/api/inbound/simulate", sim);
    dialog.value = false;
    ElMessage.success(data.replied ? "已处理并已回复" : "已记录（未触发指令）");
    await load();
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail ?? "模拟失败");
  }
}

onMounted(async () => {
  const { data } = await api.get("/api/clients");
  clients.value = data.items;
  sim.client_uid = clients.value[0]?.client_uid ?? "";
  await load();
});
</script>