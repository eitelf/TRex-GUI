// Test double for the bridge: a fetch mock with scripted responses plus a controllable
// WebSocket. Components and the real api client run unchanged on top of it.
import { vi } from "vitest";

import type { PortInfo, ServerInfo } from "../api/types";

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
  };

  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^\/api/, "");
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    const h = handlers.get(key) ?? defaults[key];
    const r = (h ? h(body) : undefined) ?? {};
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
