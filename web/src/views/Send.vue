<template>
  <div class="page-card">
    <el-form label-width="110px" style="max-width: 720px">
      <el-form-item label="客户端">
        <el-select v-model="clientUid" placeholder="选择客户端" style="width: 100%" @change="loadConversations">
          <el-option v-for="item in clients" :key="item.client_uid" :label="item.client_uid" :value="item.client_uid" />
        </el-select>
      </el-form-item>

      <el-form-item label="会话">
        <el-select v-model="conversationId" placeholder="选择会话" filterable style="width: 100%">
          <el-option
            v-for="item in conversations"
            :key="item.conversation_id"
            :label="`${item.conversation_name || item.conversation_id} (${item.conversation_type})`"
            :value="item.conversation_id"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="动作">
        <el-radio-group v-model="actionType">
          <el-radio-button value="send_text">文本</el-radio-button>
          <el-radio-button value="send_image">图片</el-radio-button>
          <el-radio-button value="send_file">文件</el-radio-button>
        </el-radio-group>
      </el-form-item>

      <el-form-item v-if="actionType === 'send_text'" label="内容">
        <el-input v-model="content" type="textarea" :rows="4" placeholder="消息内容" />
      </el-form-item>

      <el-form-item v-else label="选择文件">
        <input type="file" @change="onFile" />
        <div class="muted" v-if="mediaId">media_id: {{ mediaId }}</div>
      </el-form-item>

      <el-form-item label="幂等键">
        <el-input v-model="idempotencyKey" placeholder="可留空，重复提交请填同一个值" />
      </el-form-item>

      <el-form-item>
        <el-button type="primary" :loading="sending" @click="send">发送</el-button>
        <el-button @click="resetForm">重置</el-button>
      </el-form-item>
    </el-form>

    <el-alert v-if="lastResult" type="success" :closable="false" style="margin-top: 8px">
      <pre class="result">{{ lastResult }}</pre>
    </el-alert>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import api, { ClientItem, ConversationItem } from "../api";

const clients = ref<ClientItem[]>([]);
const conversations = ref<ConversationItem[]>([]);
const clientUid = ref(localStorage.getItem("imrelay_client_uid") ?? "");
const conversationId = ref("");
const actionType = ref("send_text");
const content = ref("你好，这是一条测试消息");
const idempotencyKey = ref("");
const mediaId = ref("");
const fileName = ref("");
const sending = ref(false);
const lastResult = ref("");

async function loadClients() {
  const { data } = await api.get("/api/clients");
  clients.value = data.items;
  if (!clientUid.value && clients.value.length) {
    clientUid.value = clients.value[0].client_uid;
  }
  await loadConversations();
}

async function loadConversations() {
  if (!clientUid.value) return;
  const { data } = await api.get("/api/conversations", { params: { client_uid: clientUid.value } });
  conversations.value = data.items;
  if (!conversations.value.some((item) => item.conversation_id === conversationId.value)) {
    conversationId.value = conversations.value[0]?.conversation_id ?? "";
  }
}

async function onFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  fileName.value = file.name;
  const form = new FormData();
  form.append("file", file);
  form.append("client_uid", clientUid.value);
  form.append("kind", actionType.value === "send_image" ? "image" : "file");
  const { data } = await api.post("/v1/media", form);
  mediaId.value = data.media_id;
  ElMessage.success(`已上传 ${file.name}（${data.size} 字节）`);
}

async function send() {
  if (!clientUid.value || !conversationId.value) {
    ElMessage.warning("请选择客户端和会话");
    return;
  }
  if (actionType.value !== "send_text" && !mediaId.value) {
    ElMessage.warning("请先上传文件");
    return;
  }
  sending.value = true;
  try {
    const { data } = await api.post("/api/send", {
      client_uid: clientUid.value,
      conversation_id: conversationId.value,
      conversation_type: conversations.value.find((item) => item.conversation_id === conversationId.value)?.conversation_type ?? "group",
      action_type: actionType.value,
      content: content.value,
      media_id: mediaId.value || null,
      idempotency_key: idempotencyKey.value
    });
    lastResult.value = JSON.stringify(
      { delivery_id: data.delivery_id, status: data.status, notified: data.notified_connections },
      null,
      2
    );
    ElMessage.success("已入队");
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail ?? "发送失败");
  } finally {
    sending.value = false;
  }
}

function resetForm() {
  content.value = "";
  mediaId.value = "";
  fileName.value = "";
  idempotencyKey.value = "";
  lastResult.value = "";
}

onMounted(loadClients);
</script>

<style scoped>
.result {
  margin: 0;
  font-size: 12px;
}
</style>