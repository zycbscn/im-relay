<template>
  <div class="page-card">
    <div class="toolbar">
      <strong>投递记录</strong>
      <el-select v-model="status" placeholder="全部状态" clearable style="width: 160px" @change="load">
        <el-option label="pending" value="pending" />
        <el-option label="claimed" value="claimed" />
        <el-option label="executing" value="executing" />
        <el-option label="completed" value="completed" />
        <el-option label="failed" value="failed" />
      </el-select>
      <el-input v-model="clientUid" placeholder="client_uid（可选）" style="width: 260px" clearable />
      <el-button size="small" type="primary" @click="load">查询</el-button>
    </div>

    <el-table :data="items" size="small" v-loading="loading">
      <el-table-column prop="delivery_id" label="Delivery" width="230" show-overflow-tooltip />
      <el-table-column prop="action_type" label="动作" width="110" />
      <el-table-column label="状态" width="140">
        <template #default="{ row }">
          <el-tag :type="tagType(row)" size="small">{{ statusLabel(row) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="outcome" label="结果" width="120" />
      <el-table-column label="来源" width="110">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ sourceLabel(row.idempotency_key) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="attempt_id" label="尝试" width="70" />
      <el-table-column prop="created_at" label="创建时间" width="185" />
      <el-table-column label="操作" width="150">
        <template #default="{ row }">
          <el-button size="small" text type="primary" @click="show(row)">详情</el-button>
          <el-button
            v-if="row.status === 'failed'"
            size="small"
            text
            type="warning"
            @click="retry(row.delivery_id)"
          >
            重试
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-drawer v-model="drawer" title="投递详情" size="46%">
      <pre class="json">{{ current ? JSON.stringify(current, null, 2) : "" }}</pre>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import api, { DeliveryItem } from "../api";

const items = ref<DeliveryItem[]>([]);
const status = ref("");
const clientUid = ref("");
const loading = ref(false);
const drawer = ref(false);
const current = ref<DeliveryItem | null>(null);

function tagType(row: DeliveryItem) {
  if (row.status === "completed") return "success";
  if (row.status === "failed" && row.outcome === "uncertain") return "warning";
  if (row.status === "failed") return "danger";
  if (row.status === "executing") return "warning";
  return "info";
}

function sourceLabel(key?: string) {
  if (!key) return "手动";
  if (key.startsWith("reply-inbound-")) return "指令回复";
  if (key.startsWith("taskbot-")) return "定时推送";
  return "手动";
}

function statusLabel(row: DeliveryItem) {
  if (row.status === "failed" && row.outcome === "uncertain") return "已发送(未确认)";
  if (row.status === "failed" && row.outcome === "not_performed") return "未发送";
  return row.status;
}

async function load() {
  loading.value = true;
  try {
    const params: Record<string, string> = { limit: "100" };
    if (status.value) params.status = status.value;
    if (clientUid.value) params.client_uid = clientUid.value;
    const { data } = await api.get("/api/deliveries", { params });
    items.value = data.items;
  } finally {
    loading.value = false;
  }
}

function show(row: DeliveryItem) {
  current.value = row;
  drawer.value = true;
}

async function retry(deliveryId: string) {
  await api.post(`/api/deliveries/${deliveryId}/retry`);
  ElMessage.success("已重新入队");
  load();
}

onMounted(load);
</script>

<style scoped>
.json {
  background: #101828;
  color: #d1fadf;
  padding: 16px;
  border-radius: 8px;
  font-size: 12px;
  overflow: auto;
}
</style>