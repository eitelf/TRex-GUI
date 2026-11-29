// Live updates from the bridge WebSocket (/api/ws) with automatic reconnect.
import { useEffect, useRef, useState } from "react";

import type { LiveMessage, PortInfo, StatsSnapshot, TrexEvent } from "./types";

export interface LiveState {
  online: boolean;
  ports: PortInfo[] | null;
  portsAt: number; // Date.now() when ports last arrived (0 = never)
  stats: StatsSnapshot | null;
  events: TrexEvent[];
}

const MAX_EVENTS = 500;

export function wsUrl(loc: Location = window.location): string {
  const proto = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${loc.host}/api/ws`;
}

export function reduceLive(state: LiveState, msg: LiveMessage): LiveState {
  switch (msg.type) {
    case "ports":
      return { ...state, ports: msg.data, portsAt: Date.now() };
    case "stats":
      return { ...state, stats: msg.data };
    case "events":
      return { ...state, events: [...state.events, ...msg.data].slice(-MAX_EVENTS) };
    default:
      return state;
  }
}

export function useLive(enabled: boolean): LiveState {
  const [state, setState] = useState<LiveState>({
    online: false,
    ports: null,
    portsAt: 0,
    stats: null,
    events: [],
  });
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
