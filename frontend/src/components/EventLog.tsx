// Event & error log (#10): TRex async events, bridge/poller errors and API errors, with
// severity/text filters and clear.
import { useMemo, useState } from "react";

import type { TrexEvent } from "../api/types";
import { formatTime } from "../lib/format";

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
}

export function filterEvents(events: TrexEvent[], show: Set<Severity>, text: string) {
  const q = text.trim().toLowerCase();
  return events.filter(
    (e) =>
      show.has(e.severity) &&
      (!q || e.message.toLowerCase().includes(q) || e.source.toLowerCase().includes(q)),
  );
}

export function EventLog({ events, onClear }: Props) {
  const [show, setShow] = useState<Set<Severity>>(new Set(["error", "warning", "info"]));
  const [text, setText] = useState("");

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
          <button type="button" onClick={onClear} disabled={events.length === 0}>
            Clear
          </button>
        </div>
      </div>
      <div className="table-wrap log">
        <table aria-label="Events">
          <thead>
            <tr>
              <th>Time</th>
              <th>Severity</th>
              <th>Source</th>
              <th>Message</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((e) => {
              const sev = SEVERITIES.find((s) => s.key === e.severity)!;
              return (
                <tr key={`${e.seq}-${e.timestamp}-${e.message}`} className={`sev-row-${e.severity}`}>
                  <td className="mono">{formatTime(e.timestamp)}</td>
                  <td>
                    <span className={`sev sev-${e.severity}`}>
                      <span aria-hidden="true">{sev.icon}</span> {sev.label}
                    </span>
                  </td>
                  <td>{SOURCE_LABEL[e.source] ?? e.source}</td>
                  <td className="msg">{e.message}</td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={4} className="muted">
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
