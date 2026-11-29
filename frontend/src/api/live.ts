// Live updates from the bridge WebSocket (/api/ws) with automatic reconnect.
import { useEffect, useRef, useState } from "react";

import type {
  LiveMessage,
  PgidStats,
  PortInfo,
  StatsSnapshot,
  TrexEvent,
} from "./types";

export interface LiveState {
  online: boolean;
  ports: PortInfo[] | null;
  portsAt: number; // Date.now() when ports last arrived (0 = never)
  stats: StatsSnapshot | null;
  history: StatsSnapshot[]; // oldest first, capped (telemetry charts, #9)
  pgids: PgidStats | null;
  events: TrexEvent[];
}

export const MAX_EVENTS = 500;
export const MAX_HISTORY = 600; // 10 min at the default 1 Hz

export const EMPTY_LIVE: LiveState = {
  online: false,
  ports: null,
  portsAt: 0,
  stats: null,
  history: [],
  pgids: null,
  events: [],
};

export function wsUrl(loc: Location = window.location): string {
  const proto = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${loc.host}/api/ws`;
}

export function reduceLive(state: LiveState, msg: LiveMessage): LiveState {
  switch (msg.type) {
    case "ports":
      return { ...state, ports: msg.data, portsAt: Date.now() };
    case "stats": {
      const history = [...state.history, msg.data];
      return {
        ...state,
        stats: msg.data,
        history: history.length > MAX_HISTORY ? history.slice(-MAX_HISTORY) : history,
      };
    }
    case "pgids":
      return { ...state, pgids: msg.data };
    case "events":
      return { ...state, events: [...state.events, ...msg.data].slice(-MAX_EVENTS) };
    default:
      return state;
  }
}

export function useLive(enabled: boolean): LiveState {
  const [state, setState] = useState<LiveState>(EMPTY_LIVE);
  const retry = useRef(0);

  useEffect(() => {
    if (!enabled) return;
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
  }, [enabled]);

  return state;
}
