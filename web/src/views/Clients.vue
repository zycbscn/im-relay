<template>
  <div class="page-card">
    <div class="toolbar">
      <strong>客户端</strong>
      <el-button size="small" @click="load">刷新</el-button>
      <span class="muted">在线状态来自 WebSocket 连接</span>
    </div>
    <el-table :data="clients" size="small" v-loading="loading">
      <el-table-column prop="client_uid" label="Client UID" min-width="220" show-overflow-tooltip />
      <el-table-column prop="account_name" label="账号" width="140" />
      <el-table-column prop="version" label="版本" width="90" />
      <el-table-column prop="status" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="row.status === 'online' ? 'success' : 'info'" size="small">
            {{ row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="支持动作" min-width="220">
        <template #default="{ row }">
          <el-tag v-for="action in row.supported_actions" :key="action" size="small" style="margin-right: 6px">
            {{ action }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="last_seen_at" label="最后心跳" width="190" />
      <el-table-column label="操作" width="110">
        <template #default="{ row }">
          <el-button size="small" text type="primary" @click="select(row.client_uid)">设为当前</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import api, { ClientItem } from "../api";

const clients = ref<ClientItem[]>([]);
const loading = ref(false);

async function load() {
  loading.value = true;
  try {
    const { data } = await api.get("/api/clients");
    clients.value = data.items;
  } finally {
    loading.value = false;
  }
}

function select(clientUid: string) {
  localStorage.setItem("imrelay_client_uid", clientUid);
  ElMessage.success(`当前客户端：${clientUid}`);
}

onMounted(load);
</script>