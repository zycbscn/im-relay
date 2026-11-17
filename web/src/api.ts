import axios from "axios";

const api = axios.create({ baseURL: "/", timeout: 20000 });

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("imrelay_token");
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const url = String(error?.config?.url ?? "");
    if (url.includes("/api/auth/login")) {
      return Promise.reject(error);
    }
    if (error?.response?.status === 401 || error?.response?.status === 403) {
      localStorage.removeItem("imrelay_token");
      if (location.hash !== "#/login") {
        location.hash = "#/login";
      }
    }
    return Promise.reject(error);
  }
);

export default api;

export interface ClientItem {
  client_uid: string;
  agent_id: string;
  client_id: string;
  account_id: string;
  account_name: string;
  version: string;
  status: string;
  supported_actions: string[];
  last_seen_at: string | null;
}

export interface ConversationItem {
  client_uid: string;
  conversation_id: string;
  conversation_type: string;
  conversation_name: string;
  sendable: boolean;
}

export interface DeliveryItem {
  delivery_id: string;
  client_uid: string;
  action_type: string;
  status: string;
  outcome: string;
  attempt_id: number;
  idempotency_key?: string;
  provider_reference: string;
  error_code: string;
  error_message: string;
  created_at: string;
  completed_at: string | null;
  payload?: Record<string, any>;
}