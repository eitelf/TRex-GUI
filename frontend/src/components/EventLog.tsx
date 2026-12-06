// Event & error log (#10): TRex async events, bridge/poller errors and API errors, with
// severity/text filters and clear.
import { useMemo, useState } from "react";

import type { TimeRefStatus, TrexEvent } from "../api/types";
import { formatTime } from "../lib/format";
import { clockOffset, formatOffset } from "../lib/timeRef";

type Severity = TrexEvent["severity"];

const SEVERITIES: { key: Severity; label: string; icon: string }[] = [
  { key: "error", label: "Error", icon: "✖" },
  { key: "warning", label: "Warning", icon: "▲" },
  { key: "info", label: "Info", icon: "●" },
];

const SOURCE_LABEL: Record<string, string> = {
  server: "TRex server",
  local: "TRex client",
  bridge: "Bridge",
  api: "API",
  ui: "UI",
};

interface Props {
  events: TrexEvent[];
  onClear: () => void;
  /** server id -> name, for the Server column (#18) */
  serverNames?: Record<string, string>;
  /** servers shown on the pages; events of other servers are hidden unless "All servers" */
  shownServers?: string[];
  /** time reference (#39): times are shown in reference time when it works */
  clock?: TimeRefStatus | null;
}

/** Bridge-wide events (server null) are always shown. */
export function inView(e: TrexEvent, shown: string[] | undefined, all: boolean): boolean {
  // nothing shown (no server connected): show everything, e.g. failed connection attempts
  if (all || !shown || shown.length === 0) return true;
  return e.server === null || e.server === undefined || shown.includes(e.server);
}

export function filterEvents(events: TrexEvent[], show: Set<Severity>, text: string) {
  const q = text.trim().toLowerCase();
  return events.filter(
    (e) =>
      show.has(e.severity) &&
      (!q || e.message.toLowerCase().includes(q) || e.source.toLowerCase().includes(q)),
  );
}

export function EventLog({
  events: allEvents,
  onClear,
  serverNames = {},
  shownServers,
  clock,
}: Props) {
  const offset = clockOffset(clock);
  const refName = clock?.ok ? clock.source.toUpperCase() : null;
  const [show, setShow] = useState<Set<Severity>>(new Set(["error", "warning", "info"]));
  const [text, setText] = useState("");
  const [allServers, setAllServers] = useState(false);
  const events = useMemo(
    () => allEvents.filter((e) => inView(e, shownServers, allServers)),
    [allEvents, shownServers, allServers],
  );
  const hidden = allEvents.length - events.length;

  const counts = useMemo(() => {
    const c: Record<Severity, number> = { error: 0, warning: 0, info: 0 };
    for (const e of events) c[e.severity]++;
    return c;
  }, [events]);

  const rows = useMemo(
    () => filterEvents(events, show, text).slice().reverse(), // newest first
    [events, show, text],
  );

  const toggle = (s: Severity) => {
    const next = new Set(show);
    if (next.has(s)) next.delete(s);
    else next.add(s);
    setShow(next);
  };

  return (
    <section className="card" aria-label="Event log">
      <div className="card-head">
        <h2>Events</h2>
        <div className="row">
          {SEVERITIES.map((s) => (
            <button
              key={s.key}
              type="button"
              className={`chip sev-${s.key}`}
              aria-pressed={show.has(s.key)}
              onClick={() => toggle(s.key)}
            >
              <span aria-hidden="true">{s.icon}</span> {s.label} ({counts[s.key]})
            </button>
          ))}
          <input
            type="search"
            aria-label="Filter events"
            placeholder="Filter text…"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          {shownServers && (
            <label className="inline">
              <input
                type="checkbox"
                checked={allServers}
                onChange={(e) => setAllServers(e.target.checked)}
              />
              All servers{hidden > 0 && !allServers ? ` (+${hidden})` : ""}
            </label>
          )}
          <button type="button" onClick={onClear} disabled={allEvents.length === 0}>
            Clear
          </button>
        </div>
      </div>
      <div className="table-wrap log">
        <table aria-label="Events">
          <thead>
            <tr>
              <th title={refName ? `${refName} time (GUI clock ${formatOffset(clock!.offset_ms)})` : "GUI server clock"}>
                {refName ? `Time (${refName})` : "Time"}
              </th>
              <th>Severity</th>
              <th>Server</th>
              <th>Source</th>
              <th>Message</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((e) => {
              const sev = SEVERITIES.find((s) => s.key === e.severity)!;
              return (
                <tr key={`${e.seq}-${e.timestamp}-${e.message}`} className={`sev-row-${e.severity}`}>
                  <td className="mono">{formatTime(e.timestamp + offset)}</td>
                  <td>
                    <span className={`sev sev-${e.severity}`}>
                      <span aria-hidden="true">{sev.icon}</span> {sev.label}
                    </span>
                  </td>
                  <td>{e.server ? (serverNames[e.server] ?? e.server) : "—"}</td>
                  <td>{SOURCE_LABEL[e.source] ?? e.source}</td>
                  <td className="msg">{e.message}</td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  {events.length ? "No events match the filter." : "No events yet."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
