import { useState } from "react";

import type { NeighborInfo, PortGroup, PortInfo } from "../api/types";
import { formatSpeed } from "../lib/format";
import { roleOf } from "../lib/portGroups";
import { allowed, reason } from "../lib/portRules";
import { ConfirmDialog } from "./ConfirmDialog";
import { InfoTip } from "./InfoTip";

interface Props {
  ports: PortInfo[];
  /** port groups in effect, for the Group and Role columns (#23, #25) */
  groups?: PortGroup[];
  /** manual port names (#25) */
  names?: Record<number, string>;
  selected: Set<number>;
  onSelect: (ids: Set<number>) => void;
  busy: boolean;
  onAcquire: (ids: number[], force: boolean) => void;
  onRelease: (ids: number[]) => void;
  onServiceMode: (ids: number[], enabled: boolean) => void;
  /** name a port; null clears the name (#25) */
  onRename?: (port: number, name: string | null) => Promise<boolean>;
  /** LLDP/CDP switch per port (#26) */
  onDiscovery?: (port: number, enabled: boolean) => void;
  /** ASTF server (#8): no port groups; client side on even ports, server side on odd ones */
  astf?: boolean;
}

const STATE_LABEL: Record<PortInfo["state"], string> = {
  idle: "Idle",
  streams: "Streams loaded",
  transmitting: "Transmitting",
  paused: "Paused",
  unknown: "Unknown",
};

/** "sw-core-1 · Gi1/0/12" */
export function neighborText(n: NeighborInfo): string {
  const who = n.system_name ?? n.chassis_id ?? "unknown device";
  const where = n.port_id ?? n.port_description;
  return where ? `${who} · ${where}` : who;
}

function NameCell({
  port,
  name,
  busy,
  onRename,
}: {
  port: number;
  name: string | undefined;
  busy: boolean;
  onRename?: Props["onRename"];
}) {
  const [draft, setDraft] = useState<string | null>(null); // null = not editing
  if (!onRename) return <>{name ?? "—"}</>;
  if (draft === null)
    return (
      <span className="name-cell">
        <span data-testid={`port-name-${port}`}>
          {name ?? <span className="muted">—</span>}
        </span>
        <button
          type="button"
          className="link-button"
          aria-label={`Rename port ${port}`}
          disabled={busy}
          onClick={() => setDraft(name ?? "")}
        >
          Rename
        </button>
      </span>
    );
  const save = async () => {
    if (await onRename(port, draft.trim() || null)) setDraft(null);
  };
  return (
    <form
      className="name-cell"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <input
        aria-label={`Name of port ${port}`}
        value={draft}
        maxLength={64}
        autoFocus
        placeholder="e.g. to DUT eth1"
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setDraft(null)}
      />
      <button type="submit" disabled={busy}>
        Save
      </button>
      <button type="button" onClick={() => setDraft(null)}>
        Cancel
      </button>
    </form>
  );
}

export function PortsPanel(props: Props) {
  const { ports, selected, onSelect, busy } = props;
  const names = props.names ?? {};
  const [confirmForce, setConfirmForce] = useState(false);
  // ASTF (#36): TRex acquires/releases the whole server, so every action is on all ports
  const all = !!props.astf;
  const sel = all ? ports : ports.filter((p) => selected.has(p.port_id));
  const ids = sel.map((p) => p.port_id);
  const allChecked = ports.length > 0 && sel.length === ports.length;
  const foreign = sel.filter((p) => p.owner && !p.acquired);
  // #52: the neighbor list only when discovery runs on a port (not when it is off or
  // not possible at all, e.g. DPDK ports without software mode)
  const withDiscovery = ports.filter(
    (p) => p.discovery && p.discovery_available,
  );
  const discoveryRuns = withDiscovery.some((p) => p.discovery_active);

  const toggle = (id: number) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onSelect(next);
  };

  const btn = (
    label: string,
    action: Parameters<typeof allowed>[0],
    onClick: () => void,
  ) => (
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
          {btn(all ? "Acquire all" : "Acquire", "acquire", () =>
            props.onAcquire(ids, false),
          )}
          <button
            type="button"
            className="danger-outline"
            disabled={busy || !allowed("acquire", sel)}
            onClick={() => setConfirmForce(true)}
          >
            {all ? "Force acquire all…" : "Force acquire…"}
          </button>
          {btn(all ? "Release all" : "Release", "release", () =>
            props.onRelease(ids),
          )}
          {btn("Service mode on", "serviceMode", () =>
            props.onServiceMode(ids, true),
          )}
          {btn("Service mode off", "serviceMode", () =>
            props.onServiceMode(ids, false),
          )}
        </div>
      </div>
      {all && (
        <p className="muted small" data-testid="astf-ports-note">
          ASTF runs on the whole server: TRex acquires and releases all ports
          together (one ASTF context per server), so single ports can't be
          picked. Acquire all ports or none.
        </p>
      )}
      <div className="table-wrap">
        <table aria-label="Port list">
          <thead>
            <tr>
              {!all && (
                <th>
                  <input
                    type="checkbox"
                    aria-label="Select all ports"
                    checked={allChecked}
                    onChange={() =>
                      onSelect(
                        allChecked
                          ? new Set()
                          : new Set(ports.map((p) => p.port_id)),
                      )
                    }
                  />
                </th>
              )}
              <th>Port</th>
              <th>Name</th>
              <th>Group</th>
              <th>Role</th>
              <th>Neighbor (LLDP/CDP)</th>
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
            {ports.map((p) => {
              const r = props.groups ? roleOf(props.groups, p.port_id) : null;
              return (
                <tr
                  key={p.port_id}
                  className={
                    !all && selected.has(p.port_id) ? "selected" : undefined
                  }
                >
                  {!all && (
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select port ${p.port_id}`}
                        checked={selected.has(p.port_id)}
                        onChange={() => toggle(p.port_id)}
                      />
                    </td>
                  )}
                  <td>{p.port_id}</td>
                  <td>
                    <NameCell
                      port={p.port_id}
                      name={names[p.port_id]}
                      busy={busy}
                      onRename={props.onRename}
                    />
                  </td>
                  <td data-testid={`group-of-${p.port_id}`}>
                    {props.astf ? "ASTF (all ports)" : r ? r.group.name : "—"}
                  </td>
                  <td data-testid={`role-${p.port_id}`}>
                    {props.astf
                      ? p.port_id % 2 === 0
                        ? "Client side"
                        : "Server side"
                      : !r
                        ? "—"
                        : r.role === "source"
                          ? `Source → ${r.partner}`
                          : `Destination ← ${r.partner}`}
                  </td>
                  <td data-testid={`neighbor-${p.port_id}`}>
                    <label
                      className="check discovery-switch"
                      title={
                        (!p.discovery_hint && p.discovery_note) || undefined
                      }
                    >
                      <input
                        type="checkbox"
                        aria-label={`LLDP/CDP discovery on port ${p.port_id}`}
                        checked={p.discovery && p.discovery_available}
                        disabled={
                          busy || !props.onDiscovery || !p.discovery_available
                        }
                        onChange={(e) =>
                          props.onDiscovery?.(p.port_id, e.target.checked)
                        }
                      />
                      {!p.discovery_available ? (
                        <span className="muted">
                          {p.discovery_note ?? "not available"}
                          {p.discovery_hint && (
                            <InfoTip
                              text={p.discovery_hint}
                              testId={`neighbor-hint-${p.port_id}`}
                            />
                          )}
                        </span>
                      ) : !p.discovery ? (
                        <span className="muted">Off</span>
                      ) : p.discovery_note ? (
                        <span className="warn-text">{p.discovery_note}</span>
                      ) : p.neighbors.length === 0 ? (
                        <span className="muted">Listening…</span>
                      ) : (
                        <span>
                          {neighborText(p.neighbors[0])}{" "}
                          {[...new Set(p.neighbors.map((n) => n.protocol))].map(
                            (proto) => (
                              <span key={proto} className="tag">
                                {proto}
                              </span>
                            ),
                          )}
                        </span>
                      )}
                    </label>
                  </td>
                  <td>{p.driver ?? "—"}</td>
                  <td>{formatSpeed(p.speed_gbps)}</td>
                  <td>
                    <span
                      className={`dot ${p.link_up ? "ok" : p.link_up === false ? "bad" : ""}`}
                    />
                    {p.link_up === null ? "N/A" : p.link_up ? "Up" : "Down"}
                  </td>
                  <td>
                    {p.owner ?? "—"}
                    {p.acquired && <span className="tag">you</span>}
                  </td>
                  <td>
                    <span
                      className={`state state-${p.state}`}
                      data-testid={`state-${p.port_id}`}
                    >
                      {STATE_LABEL[p.state]}
                    </span>
                  </td>
                  <td>{p.service_mode ? "On" : "Off"}</td>
                  <td data-testid={`streams-${p.port_id}`}>
                    {!p.acquired &&
                    p.stream_count === 0 &&
                    p.state !== "idle" ? (
                      <span title="Owned by another session: TRex only shares stream details with the port owner">
                        ?
                      </span>
                    ) : (
                      p.stream_count
                    )}
                  </td>
                </tr>
              );
            })}
            {ports.length === 0 && (
              <tr>
                <td colSpan={all ? 12 : 13} className="muted">
                  No ports reported by the server.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {discoveryRuns && (
        <div className="neighbors">
          <h3 className="card-title">Neighbors (LLDP/CDP)</h3>
          <p className="card-note">
            Ports with discovery on listen for LLDP and CDP and advertise
            themselves (port number and name, this server's name) every 30 s.
            TRex needs to own the port, which runs in its filtered service mode;
            test traffic keeps running, and the discovery frames show up in the
            port counters.
          </p>
          <div className="table-wrap">
            <table aria-label="LLDP/CDP neighbors">
              <thead>
                <tr>
                  <th>Port</th>
                  <th>Protocol</th>
                  <th>System</th>
                  <th>Neighbor port</th>
                  <th>Port description</th>
                  <th>Management address</th>
                  <th>Capabilities</th>
                  <th>Platform / software</th>
                  <th>Last seen</th>
                </tr>
              </thead>
              <tbody>
                {withDiscovery.flatMap((p) =>
                  p.neighbors.length === 0
                    ? [
                        <tr key={p.port_id}>
                          <td>{p.port_id}</td>
                          <td colSpan={8} className="muted">
                            {p.discovery_note ?? "No neighbor seen yet."}
                          </td>
                        </tr>,
                      ]
                    : p.neighbors.map((n) => (
                        <tr
                          key={`${p.port_id}-${n.protocol}-${n.chassis_id}`}
                          data-testid={`nbr-${p.port_id}-${n.protocol}`}
                        >
                          <td>{p.port_id}</td>
                          <td>{n.protocol}</td>
                          <td>
                            {n.system_name ?? "—"}
                            {n.chassis_id && n.chassis_id !== n.system_name && (
                              <div className="muted small">{n.chassis_id}</div>
                            )}
                          </td>
                          <td>{n.port_id ?? "—"}</td>
                          <td>{n.port_description ?? "—"}</td>
                          <td>{n.management_address ?? "—"}</td>
                          <td>{n.capabilities.join(", ") || "—"}</td>
                          <td>
                            {[n.platform, n.system_description]
                              .filter(Boolean)
                              .join(" · ") || "—"}
                          </td>
                          <td>
                            {new Date(n.last_seen * 1000).toLocaleTimeString()}
                          </td>
                        </tr>
                      )),
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {confirmForce && (
        <ConfirmDialog
          title={all ? "Force acquire all ports?" : "Force acquire ports?"}
          confirmLabel="Force acquire"
          onCancel={() => setConfirmForce(false)}
          onConfirm={() => {
            setConfirmForce(false);
            props.onAcquire(ids, true);
          }}
        >
          <p>
            This takes ports {ids.join(", ")} away from their current owner and
            may stop traffic someone else is running.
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
