<template>
  <div class="login">
    <div class="card">
      <h1>IM Relay</h1>
      <p class="muted">输入管理令牌登录（默认 dev-admin-token）</p>
      <el-input
        v-model="token"
        type="password"
        show-password
        placeholder="admin token"
        size="large"
        @keyup.enter="submit"
      />
      <el-button type="primary" size="large" :loading="loading" class="btn" @click="submit">
        登录
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import api from "../api";

const token = ref(localStorage.getItem("imrelay_token") ?? "");
const loading = ref(false);
const router = useRouter();

async function submit() {
  if (!token.value.trim()) {
    ElMessage.warning("请输入令牌");
    return;
  }
  loading.value = true;
  try {
    localStorage.removeItem("imrelay_token");
    await api.post("/api/auth/login", { token: token.value.trim() });
    localStorage.setItem("imrelay_token", token.value.trim());
    router.push("/");
  } catch {
    ElMessage.error("令牌无效");
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.login {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 20% 20%, #1d2939, #101828);
}
.card {
  width: 360px;
  background: #fff;
  border-radius: 14px;
  padding: 32px;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.35);
}
h1 {
  margin: 0 0 6px;
  font-size: 24px;
}
.btn {
  width: 100%;
  margin-top: 18px;
}
</style>