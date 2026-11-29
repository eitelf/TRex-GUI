// Which actions are allowed for a port selection. Mirrors the STL client's rules so the UI
// disables impossible or destructive actions up front (issue #7). The server still has the
// final say, and errors are shown when it disagrees.
import type { PortInfo } from "../api/types";

export type Action =
  | "acquire"
  | "release"
  | "serviceMode"
  | "loadProfile"
  | "removeStreams"
  | "start"
  | "stop"
  | "pause"
  | "resume"
  | "update";

const ACTIVE = new Set(["transmitting", "paused"]);

export function allowed(action: Action, selected: PortInfo[], force = false): boolean {
  if (selected.length === 0) return false;
  if (action === "acquire") return selected.some((p) => !p.acquired);
  // Stop works on any running port, whoever owns it (#16: takeover after confirmation)
  if (action === "stop") return selected.some((p) => ACTIVE.has(p.state));
  const owned = selected.every((p) => p.acquired);
  if (!owned) return false; // every other action needs all selected ports acquired
  switch (action) {
    case "release":
      return selected.every((p) => !ACTIVE.has(p.state));
    case "serviceMode":
      return true;
    case "loadProfile":
    case "removeStreams":
      return selected.every((p) => !ACTIVE.has(p.state));
    case "start":
      return selected.every(
        (p) => p.stream_count > 0 && (force || !ACTIVE.has(p.state)),
      );
    case "pause":
      return selected.every((p) => p.state === "transmitting");
    case "resume":
      return selected.every((p) => p.state === "paused");
    case "update":
      return selected.every((p) => ACTIVE.has(p.state));
  }
}

export function reason(action: Action, selected: PortInfo[]): string | undefined {
  if (allowed(action, selected)) return undefined;
  if (selected.length === 0) return "Select one or more ports";
  if (action === "stop") return "No selected port is transmitting";
  if (action !== "acquire" && !selected.every((p) => p.acquired))
    return "All selected ports must be acquired";
  return "Not possible in the current port state";
}
