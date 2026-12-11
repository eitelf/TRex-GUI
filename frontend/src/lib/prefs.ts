// Per-browser options of the UI (localStorage), shared by all components that show them.
import { useSyncExternalStore } from "react";

const OPEN_TELEMETRY_KEY = "trex-gui.open-telemetry-after-start";
const CHANGED = "trex-gui:prefs-changed";

/** #44: after Start, open the Telemetry page of that traffic. On by default. */
export function getOpenTelemetry(): boolean {
  try {
    return window.localStorage.getItem(OPEN_TELEMETRY_KEY) !== "false";
  } catch {
    return true;
  }
}

export function setOpenTelemetry(on: boolean): void {
  try {
    window.localStorage.setItem(OPEN_TELEMETRY_KEY, on ? "true" : "false");
  } catch {
    /* storage unavailable: the option lasts until the page reloads */
  }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange); // other tabs
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useOpenTelemetry(): [boolean, (on: boolean) => void] {
  const on = useSyncExternalStore(subscribe, getOpenTelemetry, () => true);
  return [on, setOpenTelemetry];
}
