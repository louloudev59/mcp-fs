export type State = "stopped" | "starting" | "active" | "stopping" | "error" | "disconnected";
export type Kind = "stdio" | "http" | "sse";
export type Level = "DEBUG" | "INFO" | "SUCCESS" | "WARNING" | "ERROR";

export interface Probe {
  name: string;
  version: string;
  protocol: string;
  latency_ms: number;
  tools: { name: string; description: string }[];
}

export interface ServiceConfig {
  name: string;
  description: string;
  icon: string;
  kind: Kind;
  command: string;
  args: string[];
  cwd: string;
  env: Record<string, string>;
  secret_env: string[];
  url: string;
  port: number | null;
  endpoint: string;
  auth_required: boolean;
  autostart: boolean;
  auto_restart: boolean;
}

export interface Service extends ServiceConfig {
  id: string;
  slug: string;
  port: number;
  state: State;
  error: string;
  started_at: number | null;
  pid: number | null;
  info: Probe | null;
  local_url: string;
}

export interface Tunnel {
  id: string;
  name: string;
  provider: string;
  provider_label: string;
  service_id: string | null;
  hostname: string;
  autostart: boolean;
  state: State;
  error: string;
  url: string;
  port: number;
  started_at: number | null;
  last_started_at: number | null;
  endpoints: { service_id: string; url: string }[];
}

export interface TunnelProvider {
  id: string;
  label: string;
  installed: boolean;
  needs_hostname: boolean;
  secret_label: string;
  note: string;
}

export interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  service_id: string | null;
  created_at: number;
  last_used_at: number | null;
  revoked_at: number | null;
}

export interface McpClient {
  id: string;
  service_id: string;
  key_id: string | null;
  name: string;
  version: string;
  first_seen: number;
  last_seen: number;
  requests: number;
}

export interface Integration {
  id: string;
  name: string;
  experimental: boolean;
  service_id: string | null;
  actions: string[];
  steps: { label: string; done: boolean; hint: string }[];
  note: string;
}

export interface AppState {
  version: string;
  services: Service[];
  tunnels: Tunnel[];
  tunnel_providers: TunnelProvider[];
  router_port: number;
  keys: ApiKey[];
  clients: McpClient[];
  active_clients: number;
  integrations: Integration[];
  keyring_error: string;
  ai: { label: string; configured: boolean; model: string; model_name: string };
  settings: { notifications: boolean; login_start: boolean };
}

export interface LogEvent {
  id: number;
  ts: number;
  level: Level;
  source: "service" | "tunnel" | "routing" | "app" | "test";
  service_id: string | null;
  message: string;
}

export type Route =
  | { page: "dashboard" | "services" | "keys" | "clients" | "tunnels" | "journal" | "assistant" | "settings" }
  | { page: "integration"; id: string }
  | { page: "service"; id: string };
