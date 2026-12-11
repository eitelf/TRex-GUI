// Hash-based page routing (#17): #/server, #/traffic, #/telemetry, #/logs.
// A page can take parameters after "?", e.g. #/telemetry?server=<id>&group=<name> (#44).
// Hash URLs need no server-side rewrites, so they work behind any path/port and with the
// bridge's static file serving; back/forward and bookmarks work.
import { useMemo, useSyncExternalStore } from "react";

export const PAGES = [
  { id: "server", label: "Server" },
  { id: "traffic", label: "Traffic Profile" }, // URL stays #/traffic (#19)
  { id: "telemetry", label: "Telemetry" },
  { id: "logs", label: "Logs" },
  { id: "reports", label: "Reports" }, // test reports (#31)
] as const;

export type PageId = (typeof PAGES)[number]["id"];

export const DEFAULT_PAGE: PageId = "server";

export function parseHash(hash: string): PageId {
  const id = hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  return (PAGES.find((p) => p.id === id)?.id ?? DEFAULT_PAGE) as PageId;
}

/** Page parameters (#44): which server and which port group the page focuses on. */
export interface RouteParams {
  server?: string;
  group?: string;
}

export function parseParams(hash: string): RouteParams {
  const i = hash.indexOf("?");
  if (i < 0) return {};
  const q = new URLSearchParams(hash.slice(i + 1));
  const out: RouteParams = {};
  const server = q.get("server");
  const group = q.get("group");
  if (server) out.server = server;
  if (group) out.group = group;
  return out;
}

export function hrefFor(id: PageId, params: RouteParams = {}): string {
  const q = new URLSearchParams();
  if (params.server) q.set("server", params.server);
  if (params.group) q.set("group", params.group);
  const query = q.toString();
  return query ? `#/${id}?${query}` : `#/${id}`;
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function useRoute(): PageId {
  return useSyncExternalStore(
    subscribe,
    () => parseHash(window.location.hash),
    () => DEFAULT_PAGE,
  );
}

/** The parameters of the current page; stable while the hash does not change. */
export function useRouteParams(): RouteParams {
  const hash = useSyncExternalStore(
    subscribe,
    () => window.location.hash,
    () => "",
  );
  return useMemo(() => parseParams(hash), [hash]);
}

export function navigate(id: PageId, params: RouteParams = {}): void {
  window.location.hash = hrefFor(id, params);
}
