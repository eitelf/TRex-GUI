// Mirrors backend/src/trex_gui/adapter/models.py and service/api.py (DECISIONS.md D-012).
// Keep in sync: backend tests/test_frontend_contract.py checks these field names against
// the OpenAPI schema.

/** A test pair (#21): source sends the profile forward (direction 0); with bidirectional the
 *  destination sends the reverse (direction 1) too. */
/** Ports that test together (#21, #23): src[i] is paired with dst[i]; equal counts. */
export interface PortGroup {
  name: string;
  src: number[];
  dst: number[];
  bidirectional: boolean;
}

/** What the user defines for a saved server (server database, #18). */
export interface ServerEntryIn {
  name: string;
  host: string;
  sync_port: number;
  async_port: number;
  username: string;
  sync_timeout: number | null;
  /** start/stop TRex through trex_daemon_server on the host (#30); null = not managed */
  daemon?: DaemonSettings | null;
}

/** A saved server plus its live connection state (GET /api/servers). */
export interface ServerState {
  name: string;
  host: string;
  sync_port: number;
  async_port: number;
  username: string;
  sync_timeout: number | null;
  id: string;
  created_at: number;
  last_connected_at: number | null;
  connected: boolean;
  info: ServerInfo | null;
  port_groups: PortGroup[] | null; // null = TRex's default pairs
  /** last known state of TRex on the host, from its daemon (#30) */
  daemon_status: DaemonStatus | null;
  /** test recording in progress (#31) */
  recording: RecordingStatus | null;
  /** per-port name and LLDP/CDP switch (#25, #26); ports with defaults are absent */
  port_settings: Record<string, PortSettings>;
  effective_port_groups: PortGroup[];
  daemon?: DaemonSettings | null;
  /** TRex runs with a different config than the saved one: restart to apply (#51) */
  config_pending: boolean;
}

export interface PortSettings {
  name: string | null;
  discovery: boolean;
}

/** A device seen on a port via LLDP or CDP (#26). */
export interface NeighborInfo {
  protocol: string;
  chassis_id: string | null;
  port_id: string | null;
  port_description: string | null;
  system_name: string | null;
  system_description: string | null;
  platform: string | null;
  management_address: string | null;
  capabilities: string[];
  ttl: number | null;
  last_seen: number;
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

export type PortState =
  "idle" | "streams" | "transmitting" | "paused" | "unknown";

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
  /** LLDP/CDP (#26): switched on / running / why not / neighbors */
  discovery: boolean;
  /** false: discovery is not possible on this port (#52) */
  discovery_available: boolean;
  discovery_active: boolean;
  discovery_note: string | null;
  /** how to make discovery work, for a tooltip (#52) */
  discovery_hint: string | null;
  neighbors: NeighborInfo[];
}

export interface ProfileRequest {
  path: string;
  ports: number[];
  tunables: Record<string, string | number | boolean>;
  /** profile direction per port (#21); missing ports use port_id % 2 like the TRex console */
  directions?: Record<number, number> | null;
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
  seq: number;
  server: string | null; // server database id; null = bridge-wide
}

export type ErrorCode =
  | "not_connected"
  | "connection_failed"
  | "server_not_found"
  | "name_conflict"
  | "invalid_port_group"
  | "invalid_import"
  | "server_mode"
  | "daemon_unreachable"
  | "daemon_error"
  | "trex_config_missing"
  | "invalid_trex_config"
  | "report_not_found"
  | "client_not_found"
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
  | { type: "servers"; data: ServerState[] }
  | { type: "stats"; server: string; data: StatsSnapshot }
  | { type: "ports"; server: string; data: PortInfo[] }
  | { type: "events"; data: TrexEvent[] }
  | { type: "astf"; server: string; data: AstfStats }
  | { type: "pgids"; server: string; data: PgidStats };

export interface FlowStats {
  pg_id: number;
  tx_pkts: number;
  rx_pkts: number;
  tx_bytes: number;
  rx_bytes: number;
  tx_pps: number;
  rx_pps: number;
  tx_bps: number;
  rx_bps: number;
  tx_bps_l1: number;
  rx_bps_l1: number;
}

export interface LatencyStats {
  pg_id: number;
  average: number;
  jitter: number;
  total_min: number;
  total_max: number;
  last_max: number;
  dropped: number;
  out_of_order: number;
  dup: number;
  seq_too_high: number;
  seq_too_low: number;
  histogram: Record<string, number>;
}

export interface PgidStats {
  timestamp: number;
  flow: FlowStats[];
  latency: LatencyStats[];
  flow_rx_err: number;
  flow_tx_err: number;
  latency_old_flow: number;
  latency_bad_hdr: number;
}

// --- profile library (#15) -------------------------------------------------------------
export interface Tunable {
  name: string;
  default: string | null;
  type: string | null;
  choices: string[] | null;
  required: boolean;
  help: string | null;
}

export interface ProfileInfo {
  path: string;
  name: string;
  folder: string;
  source: string;
  kind: string;
  /** "STL" | "ASTF" (#8); null = could not tell */
  mode: string | null;
  description: string | null;
  tunables: Tunable[];
}

export interface ProfileSource {
  label: string;
  path: string;
  count: number;
  error: string | null;
}

export interface ProfileCatalog {
  sources: ProfileSource[];
  profiles: ProfileInfo[];
}

// --- ASTF (#8) ---------------------------------------------------------------------------
export interface AstfStartRequest {
  mult: number;
  duration?: number;
  nc?: boolean;
  latency_pps?: number;
  ipv6?: boolean;
}

/** Flow counters of one side (client or server), TCP and UDP added up. */
export interface AstfSide {
  active_flows: number;
  established_flows: number;
  connects: number;
  closed: number;
  tx_bytes: number;
  rx_bytes: number;
  tx_l7_bps: number;
  rx_l7_bps: number;
  errors: Record<string, number>;
}

export interface AstfLatency {
  port: number;
  tx_pkts: number;
  rx_pkts: number;
  min_usec: number;
  avg_usec: number;
  max_usec: number;
  jitter_usec: number;
  seq_errors: number;
  histogram: Record<string, number>;
}

export interface AstfStats {
  timestamp: number;
  profile_state: "idle" | "loaded" | "transmitting" | "busy";
  cps: number;
  expected_cps: number;
  client: AstfSide;
  server: AstfSide;
  latency: AstfLatency[];
}

// --- TRex daemon (#30) --------------------------------------------------------------------
export type TrexMode = "STL" | "ASTF";

export interface DaemonSettings {
  port: number;
  mode: TrexMode;
  cfg: string | null;
  cores: number | null;
  software: boolean;
  extra_args: string;
  /** platform config made in the GUI (#41); pushed to the host before each start */
  trex_config?: TrexConfig | null;
}

/** Where the platform config of a start comes from (#41). */
export type ConfigSource = "gui" | "host" | "missing";

export interface DaemonStatus {
  reachable: boolean;
  running: boolean;
  mode: TrexMode | null;
  state: string | null;
  message: string | null;
  version: string | null;
  command: string | null;
  /** gui / host / missing; null = not known (#41) */
  config: ConfigSource | null;
  /** the config the running TRex uses: the GUI's pushed file or a host file (#51) */
  running_config: "gui" | "host" | null;
  running_trex_config: TrexConfig | null;
  checked_at: number;
}

// --- TRex platform config, trex_cfg.yaml (#41) ---------------------------------------------
/** Addresses of one port: IPv4 + gateway, or fixed MACs. Other keys are kept. */
export interface TrexPortInfo {
  ip?: string | null;
  default_gw?: string | null;
  src_mac?: string | null;
  dest_mac?: string | null;
  [key: string]: unknown;
}

export interface TrexDualIf {
  socket: number;
  threads: number[];
  [key: string]: unknown;
}

export interface TrexPlatform {
  master_thread_id: number;
  latency_thread_id: number;
  dual_if: TrexDualIf[];
  [key: string]: unknown;
}

/** The first element of trex_cfg.yaml. Keys the editor does not know are kept as they are. */
export interface TrexConfig {
  version?: number;
  interfaces: string[];
  port_limit?: number | null;
  port_info?: TrexPortInfo[] | null;
  c?: number | null;
  low_end?: boolean | null;
  platform?: TrexPlatform | null;
  prefix?: string | null;
  limit_memory?: number | null;
  port_bandwidth_gb?: number | null;
  zmq_pub_port?: number | null;
  zmq_rpc_port?: number | null;
  enable_zmq_pub?: boolean | null;
  [key: string]: unknown;
}

export interface TrexConfigCheck {
  config: TrexConfig;
  yaml: string;
  warnings: string[];
}

export interface HostTrexConfig {
  present: boolean;
  yaml: string | null;
  config: TrexConfig | null;
  error: string | null;
}

/** A network card of the TRex host (daemon get_devices_info). */
export interface NicInfo {
  pci: string;
  interface: string | null;
  driver: string | null;
  vendor: string | null;
  device: string | null;
  mac: string | null;
  numa: number | null;
  active: boolean;
  dpdk_bound: boolean;
  dpdk_supported: boolean | null;
}

// --- test reports (#31) ------------------------------------------------------------------
export interface RecordingStatus {
  id: string;
  server_id: string;
  title: string;
  started_at: number;
  samples: number;
  events: number;
  actions: number;
}

export interface ReportInfo {
  id: string;
  server_id: string;
  server_name: string;
  title: string;
  note: string;
  mode: string | null;
  started_at: number;
  stopped_at: number;
  duration_s: number;
  total_lost: number;
  outages: number;
  longest_convergence_ms: number;
  max_latency_us: number | null;
  total_errors: number;
  has_pdf: boolean;
}

/** Result of importing a server list (#35): names added and updated. */
export interface ImportResult {
  added: string[];
  updated: string[];
}

/** Time reference (#39): NTP measured by the GUI server, or PTP via the host's linuxptp. */
export type TimeRefSource = "none" | "ntp" | "ptp";

export interface TimeRefSettings {
  source: TimeRefSource;
  ntp_server: string | null;
  ptp_socket: string;
  ptp_domain: number;
}

/** offset_ms = reference minus GUI clock: add it to a GUI time to get reference time. */
export interface TimeRefStatus {
  source: TimeRefSource;
  ok: boolean;
  checked_at: number;
  reference: string | null;
  offset_ms: number;
  uncertainty_ms: number | null;
  stratum: number | null;
  ptp_master_offset_ns: number | null;
  ptp_port_state: string | null;
  ptp_grandmaster: string | null;
  message: string | null;
}

export interface TimeRefInfo {
  settings: TimeRefSettings;
  status: TimeRefStatus | null;
}

// --- host network from DHCP (#49, #50): the helper trex-host-netinfo on the host ------------
export interface HostIpv4 {
  address: string;
  prefix: number;
  /** set by a DHCP client (the address has a lifetime) */
  dynamic: boolean;
  valid_lft: number | null;
}

export interface HostDhcp {
  server: string | null;
  routers: string[];
  ntp_servers: string[];
  dns: string[];
  lease_time: number | null;
}

export interface HostInterface {
  name: string;
  mac: string | null;
  state: string | null;
  ipv4: HostIpv4[];
  gateway: string | null;
  dhcp: HostDhcp | null;
  arp_ignore: number | null;
  arp_announce: number | null;
}

export interface HostNetwork {
  available: boolean;
  error: string | null;
  hostname: string | null;
  collected_at: number | null;
  stale: boolean;
  interfaces: HostInterface[];
  ntp_servers: string[];
}

export interface PortHostIp {
  port_id: number;
  interface: string | null;
  mac: string | null;
  ipv4: string | null;
  prefix: number | null;
  dhcp: boolean;
  gateway: string | null;
  usable: boolean;
  reason: string;
  warnings: string[];
  in_use: boolean;
}

export interface HostNetworkView {
  network: HostNetwork;
  ports: PortHostIp[];
}

export interface DhcpNtpServer {
  address: string;
  host: string;
  interface: string;
}
