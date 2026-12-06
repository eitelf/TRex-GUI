// Time reference (#39): the GUI-wide NTP/PTP setting and its last measurement.
import { useCallback, useEffect, useState } from "react";

import { api } from "../api/client";
import type { TimeRefInfo, TimeRefStatus } from "../api/types";

/** Seconds to add to a GUI server time to get reference time (0 without a working NTP). */
export function clockOffset(st: TimeRefStatus | null | undefined): number {
  return st?.ok ? st.offset_ms / 1000 : 0;
}

/** "+12.9 ms" */
export function formatOffset(ms: number): string {
  const v = Math.abs(ms) >= 100 ? ms.toFixed(0) : ms.toFixed(1);
  return `${ms >= 0 ? "+" : ""}${v} ms`;
}

/** One line for the status: what the reference is and how good the clock is. */
export function timeRefText(st: TimeRefStatus | null | undefined): string {
  if (!st) return "Not measured yet";
  if (!st.ok) return st.message ?? "Not available";
  if (st.source === "ptp") {
    const off = st.ptp_master_offset_ns ?? 0;
    return (
      `${st.reference ?? "PTP"} · port ${st.ptp_port_state ?? "?"} · offset to master ` +
      `${off.toLocaleString("en-US")} ns` +
      (st.message ? ` · ${st.message}` : "")
    );
  }
  const unc = st.uncertainty_ms !== null ? ` ±${st.uncertainty_ms.toFixed(1)} ms` : "";
  return `${st.reference ?? "NTP"} · GUI clock offset ${formatOffset(st.offset_ms)}${unc}`;
}

/** The setting and status, refreshed every 30 s (the bridge measures every minute). */
export function useTimeRef(): [TimeRefInfo | null, () => void] {
  const [info, setInfo] = useState<TimeRefInfo | null>(null);
  const load = useCallback(() => {
    api
      .timeRef()
      .then(setInfo)
      .catch(() => {});
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [load]);
  return [info, load];
}
