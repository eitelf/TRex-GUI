// Hash-based page routing (#17): #/server, #/traffic, #/telemetry, #/logs.
// Hash URLs need no server-side rewrites, so they work behind any path/port and with the
// bridge's static file serving; back/forward and bookmarks work.
import { useSyncExternalStore } from "react";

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

export function hrefFor(id: PageId): string {
  return `#/${id}`;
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

export function navigate(id: PageId): void {
  window.location.hash = hrefFor(id);
}
