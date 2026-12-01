import { useState } from "react";

import type { PortGroup, PortInfo } from "../api/types";
import { formatSpeed } from "../lib/format";
import { roleOf } from "../lib/portGroups";
import { allowed, reason } from "../lib/portRules";
import { ConfirmDialog } from "./ConfirmDialog";

interface Props {
  ports: PortInfo[];
  /** port groups in effect, for the Group column (#23) */
  groups?: PortGroup[];
  selected: Set<number>;
  onSelect: (ids: Set<number>) => void;
  busy: boolean;
  onAcquire: (ids: number[], force: boolean) => void;
  onRelease: (ids: number[]) => void;
  onServiceMode: (ids: number[], enabled: boolean) => void;
}

const STATE_LABEL: Record<PortInfo["state"], string> = {
  idle: "Idle",
  streams: "Streams loaded",
  transmitting: "Transmitting",
  paused: "Paused",
  unknown: "Unknown",
};

/** "Ports 0↔1 · source → 1"; "—" when the port is in no group (#23). */
function roleText(groups: PortGroup[] | undefined, port: number): string {
  const r = groups ? roleOf(groups, port) : null;
  if (!r) return "—";
  return r.role === "source"
    ? `${r.group.name} · source → ${r.partner}`
    : `${r.group.name} · destination ← ${r.partner}`;
}

export function PortsPanel(props: Props) {
  const { ports, selected, onSelect, busy } = props;
  const [confirmForce, setConfirmForce] = useState(false);
  const sel = ports.filter((p) => selected.has(p.port_id));
  const ids = sel.map((p) => p.port_id);
  const allChecked = ports.length > 0 && sel.length === ports.length;
  const foreign = sel.filter((p) => p.owner && !p.acquired);

  const toggle = (id: number) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onSelect(next);
  };

  const btn = (label: string, action: Parameters<typeof allowed>[0], onClick: () => void) => (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || !allowed(action, sel)}
      title={reason(action, sel)}
    >
      {label}
    </button>
  );

  return (
    <section className="card" aria-label="Ports">
      <div className="card-head">
        <h2>Ports</h2>
        <div className="row">
          {btn("Acquire", "acquire", () => props.onAcquire(ids, false))}
          <button
            type="button"
            className="danger-outline"
            disabled={busy || !allowed("acquire", sel)}
            onClick={() => setConfirmForce(true)}
          >
            Force acquire…
          </button>
          {btn("Release", "release", () => props.onRelease(ids))}
          {btn("Service mode on", "serviceMode", () => props.onServiceMode(ids, true))}
          {btn("Service mode off", "serviceMode", () => props.onServiceMode(ids, false))}
        </div>
      </div>
      <div className="table-wrap">
        <table aria-label="Port list">
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  aria-label="Select all ports"
                  checked={allChecked}
                  onChange={() =>
                    onSelect(allChecked ? new Set() : new Set(ports.map((p) => p.port_id)))
                  }
                />
              </th>
              <th>Port</th>
              <th>Group / role</th>
              <th>Driver</th>
              <th>Speed</th>
              <th>Link</th>
              <th>Owner</th>
              <th>State</th>
              <th>Service</th>
              <th>Streams</th>
            </tr>
          </thead>
          <tbody>
            {ports.map((p) => (
              <tr key={p.port_id} className={selected.has(p.port_id) ? "selected" : undefined}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Select port ${p.port_id}`}
                    checked={selected.has(p.port_id)}
                    onChange={() => toggle(p.port_id)}
                  />
                </td>
                <td>{p.port_id}</td>
                <td data-testid={`role-${p.port_id}`}>{roleText(props.groups, p.port_id)}</td>
                <td>{p.driver ?? "—"}</td>
                <td>{formatSpeed(p.speed_gbps)}</td>
                <td>
                  <span className={`dot ${p.link_up ? "ok" : p.link_up === false ? "bad" : ""}`} />
                  {p.link_up === null ? "N/A" : p.link_up ? "Up" : "Down"}
                </td>
                <td>
                  {p.owner ?? "—"}
                  {p.acquired && <span className="tag">you</span>}
                </td>
                <td>
                  <span className={`state state-${p.state}`} data-testid={`state-${p.port_id}`}>
                    {STATE_LABEL[p.state]}
                  </span>
                </td>
                <td>{p.service_mode ? "On" : "Off"}</td>
                <td data-testid={`streams-${p.port_id}`}>
                  {!p.acquired && p.stream_count === 0 && p.state !== "idle" ? (
                    <span title="Owned by another session: TRex only shares stream details with the port owner">
                      ?
                    </span>
                  ) : (
                    p.stream_count
                  )}
                </td>
              </tr>
            ))}
            {ports.length === 0 && (
              <tr>
                <td colSpan={10} className="muted">
                  No ports reported by the server.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {confirmForce && (
        <ConfirmDialog
          title="Force acquire ports?"
          confirmLabel="Force acquire"
          onCancel={() => setConfirmForce(false)}
          onConfirm={() => {
            setConfirmForce(false);
            props.onAcquire(ids, true);
          }}
        >
          <p>
            This takes ports {ids.join(", ")} away from their current owner and may stop
            traffic someone else is running.
          </p>
          {foreign.length > 0 && (
            <ul>
              {foreign.map((p) => (
                <li key={p.port_id}>
                  Port {p.port_id} is owned by <strong>{p.owner}</strong>
                </li>
              ))}
            </ul>
          )}
        </ConfirmDialog>
      )}
    </section>
  );
}
