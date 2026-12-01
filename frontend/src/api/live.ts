// Live updates from the bridge WebSocket (/api/ws) with automatic reconnect.
// Since #18 the socket carries every connected server; per-server data is keyed by its id.
import { useEffect, useRef, useState } from "react";

import type {
  AstfStats,
  LiveMessage,
  PgidStats,
  PortInfo,
  ServerState,
  StatsSnapshot,
  TrexEvent,
} from "./types";

export interface ServerLive {
  ports: PortInfo[] | null;
  portsAt: number; // Date.now() when ports last arrived (0 = never)
  stats: StatsSnapshot | null;
  history: StatsSnapshot[]; // oldest first, capped (telemetry charts, #9)
  pgids: PgidStats | null;
  /** ASTF servers only (#8) */
  astf: AstfStats | null;
}

export interface LiveState {
  online: boolean;
  servers: ServerState[] | null; // server database + connection state, pushed on change
  serversAt: number;
  byServer: Record<string, ServerLive>;
  events: TrexEvent[];
}

export const MAX_EVENTS = 500;
export const MAX_HISTORY = 600; // 10 min at the default 1 Hz

export const EMPTY_SERVER_LIVE: ServerLive = {
  ports: null,
  portsAt: 0,
  stats: null,
  history: [],
  pgids: null,
  astf: null,
};

export const EMPTY_LIVE: LiveState = {
  online: false,
  servers: null,
  serversAt: 0,
  byServer: {},
  events: [],
};

export function wsUrl(loc: Location = window.location): string {
  const proto = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${loc.host}/api/ws`;
}

function patch(state: LiveState, id: string, fn: (s: ServerLive) => ServerLive): LiveState {
  const cur = state.byServer[id] ?? EMPTY_SERVER_LIVE;
  return { ...state, byServer: { ...state.byServer, [id]: fn(cur) } };
}

export function reduceLive(state: LiveState, msg: LiveMessage): LiveState {
  switch (msg.type) {
    case "servers": {
      // forget live data of servers that are gone or disconnected
      const connected = new Set(msg.data.filter((s) => s.connected).map((s) => s.id));
      const byServer = Object.fromEntries(
        Object.entries(state.byServer).filter(([id]) => connected.has(id)),
      );
      return { ...state, servers: msg.data, serversAt: Date.now(), byServer };
    }
    case "ports":
      return patch(state, msg.server, (s) => ({ ...s, ports: msg.data, portsAt: Date.now() }));
    case "stats":
      return patch(state, msg.server, (s) => {
        const history = [...s.history, msg.data];
        return {
          ...s,
          stats: msg.data,
          history: history.length > MAX_HISTORY ? history.slice(-MAX_HISTORY) : history,
        };
      });
    case "pgids":
      return patch(state, msg.server, (s) => ({ ...s, pgids: msg.data }));
    case "astf":
      return patch(state, msg.server, (s) => ({ ...s, astf: msg.data }));
    case "events":
      return { ...state, events: [...state.events, ...msg.data].slice(-MAX_EVENTS) };
    default:
      return state;
  }
}

export function useLive(): LiveState {
  const [state, setState] = useState<LiveState>(EMPTY_LIVE);
  const retry = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const open = () => {
      ws = new WebSocket(wsUrl());
      ws.onopen = () => {
        retry.current = 0;
        setState((s) => ({ ...s, online: true }));
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as LiveMessage;
          setState((s) => reduceLive(s, msg));
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        setState((s) => ({ ...s, online: false }));
        if (closed) return;
        const delay = Math.min(10_000, 500 * 2 ** retry.current++);
        timer = setTimeout(open, delay);
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return state;
}
