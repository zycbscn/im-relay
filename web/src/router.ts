import { createRouter, createWebHashHistory } from "vue-router";
import Login from "./views/Login.vue";
import Overview from "./views/Overview.vue";
import Clients from "./views/Clients.vue";
import Conversations from "./views/Conversations.vue";
import Deliveries from "./views/Deliveries.vue";
import Send from "./views/Send.vue";
import Messages from "./views/Messages.vue";
import Settings from "./views/Settings.vue";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/login", component: Login, meta: { public: true } },
    { path: "/", component: Overview },
    { path: "/clients", component: Clients },
    { path: "/conversations", component: Conversations },
    { path: "/deliveries", component: Deliveries },
    { path: "/send", component: Send },
    { path: "/messages", component: Messages },
    { path: "/settings", component: Settings }
  ]
});

router.beforeEach((to) => {
  const token = localStorage.getItem("imrelay_token");
  if (!to.meta.public && !token) {
    return "/login";
  }
  if (to.path === "/login" && token) {
    return "/";
  }
  return true;
});

export default router;