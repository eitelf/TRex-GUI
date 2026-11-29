// Merge the event sources shown in the log (#10):
// - bridge history (GET /api/events, e.g. after a reload or a failed connect)
// - live WebSocket pushes
// - UI-only errors the bridge never sees (bridge unreachable, input validation); seq < 0
// Bridge events carry a unique positive seq, so duplicates between history and pushes
// collapse. "Clear" hides everything up to a seq high-water mark.
import type { TrexEvent } from "../api/types";

export function mergeEvents(
  history: TrexEvent[],
  live: TrexEvent[],
  local: TrexEvent[],
  clearedSeq: number,
): TrexEvent[] {
  const bySeq = new Map<number, TrexEvent>();
  for (const e of [...history, ...live]) {
    if (e.seq > clearedSeq) bySeq.set(e.seq, e);
  }
  return [...bySeq.values(), ...local].sort((a, b) => a.timestamp - b.timestamp);
}
