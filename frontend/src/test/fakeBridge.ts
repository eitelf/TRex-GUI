// Test double for the bridge: a fetch mock with scripted responses plus a controllable
// WebSocket. Components and the real api client run unchanged on top of it.
import { vi } from "vitest";

import type {
  PortInfo,
  PortStats,
  ProfileCatalog,
  ServerInfo,
  StatsSnapshot,
  TrexEvent,
} from "../api/types";

export interface Call {
  method: string;
  path: string;
  body: unknown;
}

type Handler = (body: unknown) => { status?: number; json?: unknown } | void;

export const SERVER: ServerInfo = {
  host: "10.0.0.5",
  version: "v3.08",
  build_date: "Nov  5 2025",
  mode: "STL",
  port_count: 2,
  core_type: "unknown",
  dp_core_count: 1,
};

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
    ...over,
  };
}

export class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  push(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
  close() {
    this.onclose?.();
  }
}

export function installFakeBridge(opts: { connected?: boolean; ports?: PortInfo[] } = {}) {
  const state = {
    connected: opts.connected ?? false,
    ports: opts.ports ?? [port(0), port(1)],
    events: [] as TrexEvent[],
    catalog: CATALOG as ProfileCatalog,
  };
  const calls: Call[] = [];
  const handlers = new Map<string, Handler>();

  const defaults: Record<string, Handler> = {
    "GET /session": () => ({
      json: {
        connected: state.connected,
        server: state.connected ? SERVER : null,
        config: state.connected ? { host: SERVER.host, sync_port: 4501, username: "me" } : null,
        bridge_version: "0.1.0",
      },
    }),
    "POST /session/connect": () => {
      state.connected = true;
      return { json: SERVER };
    },
    "POST /session/disconnect": () => {
      state.connected = false;
    },
    "GET /ports": () => ({ json: state.ports }),
    "GET /events": () => ({ json: state.events }),
    "GET /profiles": () => ({ json: state.catalog }),
    "POST /events/clear": () => {
      state.events = [];
    },
  };

  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^\/api/, "");
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    const h = handlers.get(key) ?? defaults[key];
    const r = (h ? h(body) : undefined) ?? {}; // a handler may throw to simulate a network error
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
    /** Override a route, e.g. on("POST /session/connect", () => ({status: 502, json: {...}})) */
    on: (key: string, h: Handler) => handlers.set(key, h),
    callsTo: (method: string, path: string) =>
      calls.filter((c) => c.method === method && c.path === path),
    ws: () => FakeWebSocket.instances.at(-1),
  };
}

export function apiError(status: number, code: string, message: string) {
  return () => ({ status, json: { code, message } });
}

export function portStats(port_id: number | null, over: Partial<PortStats> = {}): PortStats {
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
export function snapshot(t: number, pps: number, over: Partial<StatsSnapshot> = {}): StatsSnapshot {
  const p0 = portStats(0, {
    tx_pps: pps,
    tx_bps: pps * 512,
    tx_bps_l1: pps * 672,
    opackets: pps * t,
    tx_util: 0.1,
  });
  const p1 = portStats(1, { rx_pps: pps, rx_bps: pps * 512, rx_bps_l1: pps * 672, ipackets: pps * t });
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
    ...over,
  };
}

export const CATALOG: ProfileCatalog = {
  sources: [
    { label: "TRex examples", path: "/opt/trex/stl", count: 3, error: null },
    { label: "Custom: /profiles", path: "/profiles", count: 1, error: null },
  ],
  profiles: [
    {
      path: "/opt/trex/stl/udp_1pkt_simple.py",
      name: "udp_1pkt_simple.py",
      folder: "",
      source: "TRex examples",
      kind: "py",
      description: null,
      tunables: [],
    },
    {
      path: "/opt/trex/stl/bench.py",
      name: "bench.py",
      folder: "",
      source: "TRex examples",
      kind: "py",
      description: "Benchmark profile with selectable field engine",
      tunables: [
        { name: "size", default: "64", type: "int", choices: null, required: false, help: "packet size" },
        { name: "vm", default: null, type: "str", choices: ["var1", "var2"], required: false, help: null },
        { name: "src", default: null, type: null, choices: null, required: true, help: "source IP" },
      ],
    },
    {
      path: "/opt/trex/stl/hlt/hlt_udp_ports.py",
      name: "hlt/hlt_udp_ports.py",
      folder: "hlt",
      source: "TRex examples",
      kind: "py",
      description: "HLT UDP ports",
      tunables: [],
    },
    {
      path: "/profiles/my_test.yaml",
      name: "my_test.yaml",
      folder: "",
      source: "Custom: /profiles",
      kind: "yaml",
      description: "My own profile",
      tunables: [],
    },
  ],
};
