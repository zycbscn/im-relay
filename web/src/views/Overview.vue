<template>
  <div>
    <el-row :gutter="16">
      <el-col :span="6" v-for="card in cards" :key="card.label">
        <div class="stat">
          <div class="label">{{ card.label }}</div>
          <div class="value">{{ card.value }}</div>
        </div>
      </el-col>
    </el-row>

    <div class="page-card" style="margin-top: 16px">
      <div class="toolbar">
        <strong>最近投递</strong>
        <el-button size="small" @click="load">刷新</el-button>
        <span class="muted">更新于 {{ updatedAt }}</span>
      </div>
      <el-table :data="recent" size="small" v-loading="loading">
        <el-table-column prop="delivery_id" label="Delivery" width="240" show-overflow-tooltip />
        <el-table-column prop="action_type" label="动作" width="110" />
        <el-table-column prop="status" label="状态" width="110" />
        <el-table-column prop="outcome" label="结果" width="120" />
        <el-table-column prop="created_at" label="创建时间" width="190" />
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import api, { DeliveryItem } from "../api";

const stats = ref<any>({ deliveries: {}, clients: {}, conversations: 0 });
const recent = ref<DeliveryItem[]>([]);
const loading = ref(false);
const updatedAt = ref("-");

const cards = computed(() => [
  { label: "在线客户端", value: `${stats.value.clients?.online ?? 0} / ${stats.value.clients?.total ?? 0}` },
  { label: "投递总数", value: stats.value.deliveries?.total ?? 0 },
  { label: "成功 / 失败", value: `${stats.value.deliveries?.completed ?? 0} / ${stats.value.deliveries?.failed ?? 0}` },
  { label: "待处理", value: stats.value.deliveries?.pending ?? 0 }
]);

async function load() {
  loading.value = true;
  try {
    const [overview, deliveries] = await Promise.all([
      api.get("/api/overview"),
      api.get("/api/deliveries", { params: { limit: 10 } })
    ]);
    stats.value = overview.data;
    recent.value = deliveries.data.items;
    updatedAt.value = new Date().toLocaleTimeString();
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<style scoped>
.stat {
  background: #fff;
  border-radius: 10px;
  padding: 18px;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.06);
}
.label {
  color: #667085;
  font-size: 13px;
}
.value {
  font-size: 26px;
  font-weight: 700;
  margin-top: 6px;
}
</style>