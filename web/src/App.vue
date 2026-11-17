<template>
  <el-container class="layout" v-if="isAuthed">
    <el-aside width="210px" class="sidebar">
      <div class="brand">IM Relay</div>
      <el-menu :default-active="route.path" router class="menu">
        <el-menu-item index="/">概览</el-menu-item>
        <el-menu-item index="/clients">客户端</el-menu-item>
        <el-menu-item index="/conversations">会话目录</el-menu-item>
        <el-menu-item index="/deliveries">投递记录</el-menu-item>
        <el-menu-item index="/send">发送消息</el-menu-item>
        <el-menu-item index="/messages">入站消息</el-menu-item>
        <el-menu-item index="/settings">对接设置</el-menu-item>
      </el-menu>
      <div class="footer">
        <el-button text size="small" @click="logout">退出登录</el-button>
      </div>
    </el-aside>
    <el-container>
      <el-header class="header">
        <span class="title">{{ title }}</span>
        <span class="hint">v0.1.0</span>
      </el-header>
      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
  <router-view v-else />
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";

const route = useRoute();
const router = useRouter();
const isAuthed = computed(() => route.path !== "/login");
const title = computed(() => {
  const map: Record<string, string> = {
    "/": "系统概览",
    "/clients": "客户端管理",
    "/conversations": "会话目录",
    "/deliveries": "投递记录",
    "/send": "发送消息",
    "/messages": "入站消息",
    "/settings": "对接设置"
  };
  return map[route.path] ?? "IM Relay";
});

function logout() {
  localStorage.removeItem("imrelay_token");
  router.push("/login");
}
</script>

<style scoped>
.layout {
  min-height: 100vh;
}
.sidebar {
  background: #101828;
  color: #e4e7ec;
  display: flex;
  flex-direction: column;
}
.brand {
  font-size: 18px;
  font-weight: 700;
  padding: 20px 18px;
  letter-spacing: 1px;
  color: #fff;
}
.menu {
  background: transparent;
  border-right: none;
  flex: 1;
}
.menu :deep(.el-menu-item) {
  color: #cbd5e1;
}
.menu :deep(.el-menu-item.is-active) {
  background: #1d2939;
  color: #fff;
}
.footer {
  padding: 12px 18px;
  border-top: 1px solid #1f2a37;
}
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #fff;
  border-bottom: 1px solid #e4e7ec;
}
.title {
  font-size: 16px;
  font-weight: 600;
}
.hint {
  color: #98a2b3;
  font-size: 12px;
}
.main {
  background: #f7f8fa;
}
</style>