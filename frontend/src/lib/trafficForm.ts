// #48: the traffic form of a port group (STL) or of an ASTF server (profile path, tunables,
// multiplier, duration, options) stays until the profile is unloaded ("Remove all streams" /
// "Clear profile"). It is kept per browser (localStorage), per server and per port group, so
// a page change (for example to Telemetry after Start, #44) or a reload does not reset it.
import { useCallback, useState } from "react";

/** What the last successful "Load profile" sent: the file and the tunables text. */
export interface LoadedProfile {
  path: string;
  tunables: string;
}

const PREFIX = "trex-gui.traffic.";

export function trafficFormKey(serverId: string, scope: string): string {
  return `${PREFIX}${serverId}.${scope}`;
}

function isLoaded(v: unknown): v is LoadedProfile {
  return (
    typeof v === "object" &&
    v !== null &&
    typeof (v as LoadedProfile).path === "string" &&
    typeof (v as LoadedProfile).tunables === "string"
  );
}

/** The stored form, field by field: a missing or wrongly typed field takes its default. */
export function readTrafficForm<T extends { loaded: LoadedProfile | null }>(
  key: string,
  defaults: T,
): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return defaults;
    const stored: unknown = JSON.parse(raw);
    if (typeof stored !== "object" || stored === null) return defaults;
    const out: Record<string, unknown> = { ...defaults };
    for (const [k, d] of Object.entries(defaults)) {
      const v = (stored as Record<string, unknown>)[k];
      if (k === "loaded") out[k] = isLoaded(v) ? v : null;
      else if (typeof v === typeof d) out[k] = v;
    }
    return out as T;
  } catch {
    return defaults;
  }
}

function write(key: string, value: object | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable: the form lasts until the page changes */
  }
}

/** [form, update(patch), reset(to)]: reset removes the stored form (after an unload). */
export function useTrafficForm<T extends { loaded: LoadedProfile | null }>(
  key: string,
  defaults: T,
): [T, (patch: Partial<T>) => void, (to: T) => void] {
  const [form, setForm] = useState<T>(() => readTrafficForm(key, defaults));
  const update = useCallback(
    (patch: Partial<T>) =>
      setForm((f) => {
        const next = { ...f, ...patch };
        write(key, next);
        return next;
      }),
    [key],
  );
  const reset = useCallback(
    (to: T) => {
      write(key, null);
      setForm(to);
    },
    [key],
  );
  return [form, update, reset];
}

/** "pps=1000, size=64" from the tunables text (one key=value per line). */
export function describeTunables(text: string): string {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l !== "")
    .join(", ");
}
