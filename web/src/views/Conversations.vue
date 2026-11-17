<template>
  <div class="page-card">
    <div class="toolbar">
      <strong>会话目录</strong>
      <el-select v-model="clientUid" placeholder="全部客户端" clearable style="width: 280px" @change="load">
        <el-option v-for="item in clients" :key="item.client_uid" :label="item.client_uid" :value="item.client_uid" />
      </el-select>
      <el-select v-model="type" placeholder="全部类型" clearable style="width: 180px" @change="load">
        <el-option label="group" value="group" />
        <el-option label="internal_contact" value="internal_contact" />
        <el-option label="external_contact" value="external_contact" />
        <el-option label="self" value="self" />
      </el-select>
      <el-button size="small" @click="load">刷新</el-button>
    </div>
    <el-table :data="items" size="small" v-loading="loading">
      <el-table-column prop="conversation_name" label="名称" min-width="200" />
      <el-table-column prop="conversation_id" label="会话 ID" min-width="260" show-overflow-tooltip />
      <el-table-column prop="conversation_type" label="类型" width="150" />
      <el-table-column prop="client_uid" label="客户端" min-width="200" show-overflow-tooltip />
      <el-table-column label="可发送" width="90">
        <template #default="{ row }">
          <el-tag :type="row.sendable ? 'success' : 'info'" size="small">{{ row.sendable ? "是" : "否" }}</el-tag>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import api, { ClientItem, ConversationItem } from "../api";

const items = ref<ConversationItem[]>([]);
const clients = ref<ClientItem[]>([]);
const clientUid = ref(localStorage.getItem("imrelay_client_uid") ?? "");
const type = ref("");
const loading = ref(false);

async function load() {
  loading.value = true;
  try {
    const params: Record<string, string> = {};
    if (clientUid.value) params.client_uid = clientUid.value;
    if (type.value) params.conversation_type = type.value;
    const { data } = await api.get("/api/conversations", { params });
    items.value = data.items;
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  const { data } = await api.get("/api/clients");
  clients.value = data.items;
  await load();
});
</script>