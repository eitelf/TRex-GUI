// Test double for the bridge: a fetch mock with scripted responses plus a controllable
// WebSocket. Components and the real api client run unchanged on top of it.
import { vi } from "vitest";

import type {
  DhcpNtpServer,
  HostNetworkView,
  TimeRefInfo,
  TimeRefStatus,
  ReportInfo,
  DaemonStatus,
  NicInfo,
  TrexConfig,
  AstfSide,
  AstfStats,
  PortGroup,
  PortInfo,
  PortStats,
  ProfileCatalog,
  ServerInfo,
  ServerState,
  StatsSnapshot,
  TrexEvent,
} from "../api/types";

export interface Call {
  method: string;
  /** path with any "/servers/{id}" prefix removed, e.g. "/traffic/stop" */
  path: string;
  /** server id from the path (#18), if any */
  server: string | null;
  body: unknown;
}

type Handler = (
  body: unknown,
  server: string | null,
) => { status?: number; json?: unknown } | void;

export const SERVER: ServerInfo = {
  host: "10.0.0.5",
  version: "v3.08",
  build_date: "Nov  5 2025",
  mode: "STL",
  port_count: 2,
  core_type: "unknown",
  dp_core_count: 1,
};

export const SRV = "srv1";

/** TRex's default pairs, as the bridge computes them (#21). */
export function defaultPairs(portCount: number): PortGroup[] {
  const out: PortGroup[] = [];
  for (let i = 0; i + 1 < portCount; i += 2)
    out.push({
      name: `Ports ${i}\u2194${i + 1}`,
      src: [i],
      dst: [i + 1],
      bidirectional: true,
    });
  return out;
}

/** effective_port_groups as the bridge derives it: stored groups or TRex's pairs. */
export function withEffectiveGroups(s: ServerState): ServerState {
  return {
    ...s,
    effective_port_groups:
      s.port_groups ??
      (s.connected && s.info ? defaultPairs(s.info.port_count) : []),
  };
}

export function serverState(over: Partial<ServerState> = {}): ServerState {
  return withEffectiveGroups({
    id: SRV,
    name: "Lab A",
    host: "10.0.0.5",
    sync_port: 4501,
    async_port: 4500,
    username: "me",
    sync_timeout: null,
    created_at: 1_700_000_000,
    last_connected_at: null,
    connected: false,
    info: null,
    port_groups: null,
    daemon: null,
    daemon_status: null,
    recording: null,
    config_pending: false,
    port_settings: {},
    effective_port_groups: [],
    ...over,
  });
}

export function port(id: number, over: Partial<PortInfo> = {}): PortInfo {
  return {
    port_id: id,
    driver: "net_memif",
    description: null,
    speed_gbps: 10,
    link_up: true,
    owner: null,
    acquired: false,
    state: "idle",
    service_mode: false,
    src_mac: null,
    src_ipv4: null,
    stream_count: 0,
    discovery: false,
    discovery_available: true,
    discovery_active: false,
    discovery_note: null,
    discovery_hint: null,
    neighbors: [],
    ...over,
  };
}

const PER_SERVER = new Set(["stats", "ports", "pgids"]);

export class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  /** Per-server messages default to the first server ("srv1") unless they name one. */
  push(msg: { type: string; server?: string; [k: string]: unknown }) {
    const m =
      PER_SERVER.has(msg.type) && !msg.server ? { ...msg, server: SRV } : msg;
    this.onmessage?.({ data: JSON.stringify(m) });
  }
  close() {
    this.onclose?.();
  }
}

export function timeRefStatus(
  over: Partial<TimeRefStatus> = {},
): TimeRefStatus {
  return {
    source: "ntp",
    ok: true,
    checked_at: 1_700_000_000,
    reference: "NTP ntp.lab (stratum 2, ref 10.0.0.1)",
    offset_ms: 12.5,
    uncertainty_ms: 0.4,
    stratum: 2,
    ptp_master_offset_ns: null,
    ptp_port_state: null,
    ptp_grandmaster: null,
    message: null,
    ...over,
  };
}

export function installFakeBridge(
  opts: {
    connected?: boolean;
    ports?: PortInfo[];
    servers?: ServerState[];
  } = {},
) {
  const state = {
    servers: opts.servers ?? [
      opts.connected
        ? serverState({
            connected: true,
            info: SERVER,
            last_connected_at: 1_700_000_100,
          })
        : serverState(),
    ],
    ports: opts.ports ?? [port(0), port(1)],
    /** ports per server id; servers not listed here use `ports` */
    portsBy: {} as Record<string, PortInfo[]>,
    events: [] as TrexEvent[],
    catalog: CATALOG as ProfileCatalog,
    astf: astfStats(),
    reports: [] as ReportInfo[],
    timeref: {
      settings: {
        source: "none",
        ntp_server: null,
        ptp_socket: "/var/run/ptp4lro",
        ptp_domain: 0,
      },
      status: null,
    } as TimeRefInfo,
    dhcpNtp: [] as DhcpNtpServer[],
    hostNetwork: {
      network: {
        available: false,
        error: "no host network data on the host",
        hostname: null,
        collected_at: null,
        stale: false,
        interfaces: [],
        ntp_servers: [],
      },
      ports: [],
    } as HostNetworkView,
  };
  const calls: Call[] = [];
  const handlers = new Map<string, Handler>();
  const find = (id: string | null) => state.servers.find((x) => x.id === id);
  let nextId = 1;

  const defaults: Record<string, Handler> = {
    "GET /servers": () => ({ json: state.servers.map(withEffectiveGroups) }),
    "POST /servers": (body) => {
      const e = body as ServerState;
      const created = serverState({
        ...e,
        id: `new${nextId++}`,
        connected: false,
        info: null,
      });
      state.servers = [...state.servers, created];
      return { status: 201, json: created };
    },
    // server list import (#35): names already there are updated, the rest added
    "POST /servers/import": (body) => {
      const text = (body as { file: string }).file;
      const names = [...text.matchAll(/name:\s*(.+)/g)].map((x) => x[1].trim());
      const known = new Set(state.servers.map((x) => x.name.toLowerCase()));
      const added = names.filter((n) => !known.has(n.toLowerCase()));
      for (const n of added)
        state.servers = [
          ...state.servers,
          serverState({ id: `new${nextId++}`, name: n }),
        ];
      return {
        json: {
          added,
          updated: names.filter((n) => known.has(n.toLowerCase())),
        },
      };
    },
    "PUT /servers/:id": (body, id) => {
      state.servers = state.servers.map((x) =>
        x.id === id ? { ...x, ...(body as object) } : x,
      );
      return { json: find(id) };
    },
    "DELETE /servers/:id": (_b, id) => {
      state.servers = state.servers.filter((x) => x.id !== id);
    },
    "POST /connect": (_b, id) => {
      state.servers = state.servers.map((x) =>
        x.id === id
          ? {
              ...x,
              connected: true,
              info: SERVER,
              last_connected_at: Date.now() / 1000,
            }
          : x,
      );
      return { json: SERVER };
    },
    "POST /disconnect": (_b, id) => {
      state.servers = state.servers.map((x) =>
        x.id === id ? { ...x, connected: false, info: null } : x,
      );
    },
    // TRex daemon (#30): start/stop TRex, then (by default) connect
    // test recording and reports (#31)
    "POST /recording": (body, id) => {
      const { title } = body as { title: string };
      const recording = {
        id: `rec${nextId++}`,
        server_id: id!,
        title: title || "Lab A test",
        started_at: Date.now() / 1000,
        samples: 0,
        events: 0,
        actions: 0,
      };
      state.servers = state.servers.map((x) =>
        x.id === id ? { ...x, recording } : x,
      );
      return { status: 201, json: recording };
    },
    "POST /recording/stop": (_b, id) => {
      const s = find(id)!;
      const r = reportInfo({
        id: s.recording!.id,
        title: s.recording!.title,
        server_id: id!,
      });
      state.reports = [r, ...state.reports];
      state.servers = state.servers.map((x) =>
        x.id === id ? { ...x, recording: null } : x,
      );
      return { json: r };
    },
    "GET /reports": () => ({ json: state.reports }),
    "DELETE /reports/:id": (body) => {
      const { id } = body as { id: string };
      state.reports = state.reports.filter((r) => r.id !== id);
    },
    "GET /daemon": (_b, id) => ({ json: find(id)?.daemon_status }),
    "POST /daemon/start": (body, id) => {
      const { mode, connect } = body as {
        mode: "STL" | "ASTF" | null;
        connect: boolean;
      };
      const s = find(id)!;
      const m = mode ?? s.daemon?.mode ?? "STL";
      const status = daemonStatus({ running: true, mode: m, state: "Running" });
      state.servers = state.servers.map((x) =>
        x.id === id
          ? {
              ...x,
              daemon_status: status,
              ...(connect
                ? { connected: true, info: { ...SERVER, mode: m } }
                : {}),
            }
          : x,
      );
      return { json: withEffectiveGroups(find(id)!) };
    },
    "POST /daemon/restart": (body, id) => {
      const { mode, connect } = body as {
        mode: "STL" | "ASTF" | null;
        connect: boolean;
      };
      const s = find(id)!;
      const m = mode ?? s.daemon_status?.mode ?? s.daemon?.mode ?? "STL";
      state.servers = state.servers.map((x) =>
        x.id === id
          ? {
              ...x,
              config_pending: false,
              daemon_status: daemonStatus({
                running: true,
                mode: m,
                state: "Running",
              }),
              ...(connect
                ? { connected: true, info: { ...SERVER, mode: m } }
                : {}),
            }
          : x,
      );
      return { json: withEffectiveGroups(find(id)!) };
    },
    "POST /daemon/stop": (_b, id) => {
      state.servers = state.servers.map((x) =>
        x.id === id
          ? {
              ...x,
              connected: false,
              info: null,
              daemon_status: daemonStatus(),
            }
          : x,
      );
      return { json: withEffectiveGroups(find(id)!) };
    },
    "GET /daemon/log": () => ({
      json: { log: "Starting TRex v3.08 please wait ...\n" },
    }),
    // TRex platform config (#41)
    "GET /trex-config/devices": () => ({ json: NICS }),
    "GET /trex-config/host": () => ({
      json: { present: false, yaml: null, config: null, error: "No such file" },
    }),
    "PUT /trex-config": (body, id) => {
      const { config } = body as { config: TrexConfig | null };
      state.servers = state.servers.map((x) =>
        x.id === id
          ? {
              ...x,
              daemon: { ...(x.daemon ?? DEFAULT_DAEMON), trex_config: config },
              daemon_status: x.daemon_status
                ? { ...x.daemon_status, config: config ? "gui" : null }
                : x.daemon_status,
              config_pending: !!x.daemon_status?.running, // #51: saved while TRex runs
            }
          : x,
      );
      return { json: withEffectiveGroups(find(id)!) };
    },
    "POST /trex-config/check": (body) => {
      const { config } = body as { config: TrexConfig };
      return { json: { config, yaml: fakeYaml(config), warnings: [] } };
    },
    "POST /trex-config/parse": (body) => {
      const text = (body as { file: string }).file;
      if (text.includes("bad"))
        return {
          status: 422,
          json: {
            code: "invalid_trex_config",
            message: "interfaces: TRex needs at least 2 ports",
          },
        };
      return {
        json: { config: PARSED_CFG, yaml: fakeYaml(PARSED_CFG), warnings: [] },
      };
    },
    "PUT /port-groups": (body, id) => {
      const groups = (body as { groups: PortGroup[] | null }).groups;
      state.servers = state.servers.map((x) =>
        x.id === id ? { ...x, port_groups: groups } : x,
      );
      return { json: withEffectiveGroups(find(id)!) };
    },
    "PUT /ports/:port/settings": (body, id) => {
      const { port: pid, ...changes } = body as {
        port: number;
        name?: string | null;
      };
      state.servers = state.servers.map((x) => {
        if (x.id !== id) return x;
        const cur = x.port_settings[pid] ?? { name: null, discovery: false };
        const next = { ...cur, ...changes };
        if (typeof next.name === "string") next.name = next.name.trim() || null;
        const settings = { ...x.port_settings };
        if (next.name === null && !next.discovery) delete settings[pid];
        else settings[pid] = next;
        return { ...x, port_settings: settings };
      });
      return { json: withEffectiveGroups(find(id)!) };
    },
    "GET /ports": (_b, id) => ({
      json: (id && state.portsBy[id]) ?? state.ports,
    }),
    "GET /events": () => ({ json: state.events }),
    // time reference (#39): NTP answers with a +12.5 ms offset of the GUI clock
    "GET /timeref": () => ({ json: state.timeref }),
    "PUT /timeref": (body) => {
      const settings = body as TimeRefInfo["settings"];
      state.timeref = {
        settings,
        status:
          settings.source === "none"
            ? null
            : timeRefStatus({ source: settings.source }),
      };
      return { json: state.timeref };
    },
    "POST /timeref/check": () => ({ json: state.timeref }),
    "GET /timeref/dhcp-ntp": () => ({ json: state.dhcpNtp }),
    "GET /host-network": () => ({ json: state.hostNetwork }),
    "POST /ports/ipv4": (body) => {
      const b = body as { port: number; src_ipv4: string };
      state.ports = state.ports.map((p) =>
        p.port_id === b.port ? { ...p, src_ipv4: b.src_ipv4 } : p,
      );
    },
    "GET /astf/stats": () => ({ json: state.astf }),
    "GET /profiles": () => ({ json: state.catalog }),
    "POST /events/clear": () => {
      state.events = [];
    },
  };

  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    let path = url.replace(/^\/api/, "");
    let server: string | null = null;
    const m = path.match(/^\/servers\/([^/]+)(\/.*)?$/);
    if (m && m[1] !== "import") {
      server = decodeURIComponent(m[1]);
      path = m[2] ?? "/servers/:id";
    }
    // a file upload (#35) is recorded as { file: its text }
    const body =
      init?.body instanceof Blob
        ? { file: await init.body.text() }
        : init?.body
          ? JSON.parse(String(init.body))
          : undefined;
    calls.push({ method, path, server, body });
    const key = `${method} ${path}`;
    // per-port routes (#25): the handler gets the port number in the body as "port"
    const pm = path.match(/^\/ports\/(\d+)\/settings$/);
    const rm = path.match(/^\/reports\/([^/]+)$/); // /reports/{id} (#31)
    const route = pm
      ? `${method} /ports/:port/settings`
      : rm
        ? `${method} /reports/:id`
        : key;
    const h = handlers.get(key) ?? handlers.get(route) ?? defaults[route];
    const routeBody = pm
      ? { ...(body as object), port: Number(pm[1]) }
      : rm
        ? { ...(body as object), id: decodeURIComponent(rm[1]) }
        : body;
    const r = (h ? h(routeBody, server) : undefined) ?? {}; // a handler may throw = network error
    const status = r.status ?? (r.json === undefined ? 204 : 200);
    return new Response(status === 204 ? null : JSON.stringify(r.json), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });

  FakeWebSocket.instances = [];
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("WebSocket", FakeWebSocket);

  return {
    state,
    calls,
    /** Override a route by method + server-relative path, e.g. on("POST /connect", ...) */
    on: (key: string, h: Handler) => handlers.set(key, h),
    callsTo: (method: string, path: string, server?: string) =>
      calls.filter(
        (c) =>
          c.method === method &&
          c.path === path &&
          (server === undefined || c.server === server),
      ),
    ws: () => FakeWebSocket.instances.at(-1),
  };
}

export function apiError(status: number, code: string, message: string) {
  return () => ({ status, json: { code, message } });
}

export function portStats(
  port_id: number | null,
  over: Partial<PortStats> = {},
): PortStats {
  return {
    port_id,
    opackets: 0,
    ipackets: 0,
    obytes: 0,
    ibytes: 0,
    oerrors: 0,
    ierrors: 0,
    tx_pps: 0,
    rx_pps: 0,
    tx_bps: 0,
    rx_bps: 0,
    tx_bps_l1: 0,
    rx_bps_l1: 0,
    tx_util: 0,
    rx_util: 0,
    ...over,
  };
}

/** A stats snapshot where port 0 sends `pps` and port 1 receives it (loopback). */
export function snapshot(
  t: number,
  pps: number,
  over: Partial<StatsSnapshot> = {},
): StatsSnapshot {
  const p0 = portStats(0, {
    tx_pps: pps,
    tx_bps: pps * 512,
    tx_bps_l1: pps * 672,
    opackets: pps * t,
    tx_util: 0.1,
  });
  const p1 = portStats(1, {
    rx_pps: pps,
    rx_bps: pps * 512,
    rx_bps_l1: pps * 672,
    ipackets: pps * t,
  });
  const total = portStats(null, {
    tx_pps: pps,
    rx_pps: pps,
    tx_bps: pps * 512,
    rx_bps: pps * 512,
    tx_bps_l1: pps * 672,
    rx_bps_l1: pps * 672,
    opackets: pps * t,
    ipackets: pps * t,
  });
  return {
    timestamp: t,
    global: { cpu_util: 12.5, rx_cpu_util: 3, rx_drop_bps: 0, queue_full: 0 },
    ports: { "0": p0, "1": p1 },
    total,
    ...over,
  };
}

export function event(seq: number, over: Partial<TrexEvent> = {}): TrexEvent {
  return {
    timestamp: 1_700_000_000 + seq,
    severity: "info",
    source: "server",
    message: `event ${seq}`,
    seq,
    server: null,
    ...over,
  };
}

export const CATALOG: ProfileCatalog = {
  sources: [
    { label: "TRex examples", path: "/opt/trex/stl", count: 3, error: null },
    { label: "Custom: /profiles", path: "/profiles", count: 1, error: null },
    {
      label: "TRex ASTF examples",
      path: "/opt/trex/astf",
      count: 1,
      error: null,
    },
  ],
  profiles: [
    {
      path: "/opt/trex/stl/udp_1pkt_simple.py",
      name: "udp_1pkt_simple.py",
      folder: "",
      source: "TRex examples",
      kind: "py",
      mode: "STL",
      description: null,
      tunables: [],
    },
    {
      path: "/opt/trex/stl/bench.py",
      name: "bench.py",
      folder: "",
      source: "TRex examples",
      kind: "py",
      mode: "STL",
      description: "Benchmark profile with selectable field engine",
      tunables: [
        {
          name: "size",
          default: "64",
          type: "int",
          choices: null,
          required: false,
          help: "packet size",
        },
        {
          name: "vm",
          default: null,
          type: "str",
          choices: ["var1", "var2"],
          required: false,
          help: null,
        },
        {
          name: "src",
          default: null,
          type: null,
          choices: null,
          required: true,
          help: "source IP",
        },
      ],
    },
    {
      path: "/opt/trex/stl/hlt/hlt_udp_ports.py",
      name: "hlt/hlt_udp_ports.py",
      folder: "hlt",
      source: "TRex examples",
      kind: "py",
      mode: "STL",
      description: "HLT UDP ports",
      tunables: [],
    },
    {
      path: "/profiles/my_test.yaml",
      name: "my_test.yaml",
      folder: "",
      source: "Custom: /profiles",
      kind: "yaml",
      mode: "STL",
      description: "My own profile",
      tunables: [],
    },
    {
      path: "/opt/trex/astf/http_simple.py",
      name: "http_simple.py",
      folder: "",
      source: "TRex ASTF examples",
      kind: "py",
      mode: "ASTF",
      description: "HTTP flows from a capture",
      tunables: [],
    },
  ],
};

/** An ASTF stats sample (#8). */
export function astfStats(over: Partial<AstfStats> = {}): AstfStats {
  const side = (o: Partial<AstfSide> = {}): AstfSide => ({
    active_flows: 0,
    established_flows: 0,
    connects: 0,
    closed: 0,
    tx_bytes: 0,
    rx_bytes: 0,
    tx_l7_bps: 0,
    rx_l7_bps: 0,
    errors: {},
    ...o,
  });
  return {
    timestamp: 1_700_000_000,
    profile_state: "idle",
    cps: 0,
    expected_cps: 0,
    client: side(),
    server: side(),
    latency: [],
    ...over,
  };
}

const DEFAULT_DAEMON = {
  port: 8090,
  mode: "ASTF" as const,
  cfg: null,
  cores: null,
  software: false,
  extra_args: "",
};

/** The host's NICs (#41): a management NIC, two DPDK NICs and one DPDK does not know. */
export const NICS: NicInfo[] = [
  nic("0000:01:00.0", "eno1", "igb", { active: true }),
  nic("0000:03:00.0", "ens3f0", "i40e"),
  nic("0000:03:00.1", "ens3f1", "i40e"),
  nic("0000:82:00.0", "enp130s0f0", "qlcnic", {
    dpdk_supported: null,
    numa: 1,
  }),
];

function nic(
  pci: string,
  iface: string,
  driver: string,
  over: Partial<NicInfo> = {},
): NicInfo {
  return {
    pci,
    interface: iface,
    driver,
    vendor: "Intel Corporation",
    device: "Ethernet",
    mac: "52:54:00:00:00:01",
    numa: 0,
    active: false,
    dpdk_bound: false,
    dpdk_supported: true,
    ...over,
  };
}

/** What the fake bridge reads from any imported file (#41). */
export const PARSED_CFG: TrexConfig = {
  version: 2,
  interfaces: ["05:00.0", "05:00.1"],
  rx_desc: 1024,
};

/** Not real YAML, but enough to see what the editor sent. */
export function fakeYaml(cfg: TrexConfig): string {
  return `- ${Object.entries(cfg)
    .map(([k, v]) => `${k}: ${JSON.stringify(v)}`)
    .join("\n  ")}\n`;
}

/** A TRex daemon status (#30); defaults: daemon reachable, TRex stopped. */
export function daemonStatus(over: Partial<DaemonStatus> = {}): DaemonStatus {
  return {
    reachable: true,
    running: false,
    mode: null,
    state: "Idle",
    message: "TRex is Idle",
    version: "v3.08",
    command: null,
    config: "host",
    running_config: null,
    running_trex_config: null,
    checked_at: 1_700_000_000,
    ...over,
  };
}

/** A finished report (#31). */
export function reportInfo(over: Partial<ReportInfo> = {}): ReportInfo {
  return {
    id: "rep1",
    server_id: SRV,
    server_name: "Lab A",
    title: "Pull cable A",
    note: "",
    mode: "STL",
    started_at: 1_700_000_000,
    stopped_at: 1_700_000_065,
    duration_s: 65,
    total_lost: 2350,
    outages: 1,
    longest_convergence_ms: 2350,
    max_latency_us: 24800,
    total_errors: 0,
    has_pdf: true,
    ...over,
  };
}
