// Mirrors backend/src/trex_gui/adapter/models.py and service/api.py (DECISIONS.md D-012).
// Keep in sync: backend tests/test_frontend_contract.py checks these field names against
// the OpenAPI schema.

export interface ConnectionConfig {
  host: string;
  sync_port: number;
  async_port: number;
  username: string;
  sync_timeout: number | null;
  async_timeout: number | null;
}

export interface ServerInfo {
  host: string;
  version: string;
  build_date: string | null;
  mode: string;
  port_count: number;
  core_type: string | null;
  dp_core_count: number | null;
}

export interface SessionState {
  connected: boolean;
  server: ServerInfo | null;
  config: ConnectionConfig | null;
  bridge_version: string;
}

export type PortState = "idle" | "streams" | "transmitting" | "paused" | "unknown";

export interface PortInfo {
  port_id: number;
  driver: string | null;
  description: string | null;
  speed_gbps: number | null;
  link_up: boolean | null;
  owner: string | null;
  acquired: boolean;
  state: PortState;
  service_mode: boolean;
  src_mac: string | null;
  src_ipv4: string | null;
  stream_count: number;
}

export interface ProfileRequest {
  path: string;
  ports: number[];
  tunables: Record<string, string | number | boolean>;
}

export interface StartRequest {
  ports: number[];
  mult: string;
  duration: number;
  force: boolean;
}

export interface PortStats {
  port_id: number | null;
  opackets: number;
  ipackets: number;
  obytes: number;
  ibytes: number;
  oerrors: number;
  ierrors: number;
  tx_pps: number;
  rx_pps: number;
  tx_bps: number;
  rx_bps: number;
  tx_bps_l1: number;
  rx_bps_l1: number;
  tx_util: number;
  rx_util: number;
}

export interface StatsSnapshot {
  timestamp: number;
  global: Record<string, number>;
  ports: Record<string, PortStats>;
  total: PortStats;
}

export interface TrexEvent {
  timestamp: number;
  severity: "info" | "warning" | "error";
  source: string;
  message: string;
}

export type ErrorCode =
  | "not_connected"
  | "connection_failed"
  | "timeout"
  | "api_version_mismatch"
  | "port_not_acquired"
  | "port_owned"
  | "invalid_profile"
  | "invalid_state"
  | "trex_error"
  | "unauthorized"
  | "validation_error"
  | "network_error";

export type LiveMessage =
  | { type: "hello"; data: { version: string; interval: number } }
  | { type: "stats"; data: StatsSnapshot }
  | { type: "ports"; data: PortInfo[] }
  | { type: "events"; data: TrexEvent[] };
