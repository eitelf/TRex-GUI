// Port groups (#21): TRex tests always run on a pair of ports, a source and a destination.
// Defaults are TRex's pairs (0<->1, 2<->3, ...); groups are stored with the server entry on
// the GUI server (central, D-021).
import { useState } from "react";

import type { PortGroup, PortInfo } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

interface Props {
  ports: PortInfo[];
  /** groups in effect (stored, or TRex's default pairs) */
  groups: PortGroup[];
  /** true while no custom groups are stored (TRex's default pairs are used) */
  isDefault: boolean;
  busy: boolean;
  onSave: (groups: PortGroup[] | null) => Promise<unknown>;
}

/** Ports in no group: TRex cannot run a test on them alone. */
export function ungroupedPorts(ports: PortInfo[], groups: PortGroup[]): number[] {
  const used = new Set(groups.flatMap((g) => [g.src, g.dst]));
  return ports.map((p) => p.port_id).filter((id) => !used.has(id));
}

/** Client-side check, same rules as the bridge (which has the final say). */
export function groupProblems(groups: PortGroup[], portIds: number[]): string[] {
  const out: string[] = [];
  const names = new Set<string>();
  const used = new Map<number, string>();
  for (const g of groups) {
    const label = g.name.trim() || "(unnamed)";
    if (!g.name.trim()) out.push("Every group needs a name.");
    else if (names.has(g.name.trim().toLowerCase())) out.push(`Duplicate group name "${label}".`);
    names.add(g.name.trim().toLowerCase());
    if (g.src === g.dst) out.push(`"${label}": source and destination must be different ports.`);
    for (const p of [g.src, g.dst]) {
      if (!portIds.includes(p)) out.push(`"${label}": port ${p} does not exist.`);
      else if (used.has(p) && used.get(p) !== label)
        out.push(`Port ${p} is in "${used.get(p)}" and "${label}"; a port can be in one group only.`);
      used.set(p, label);
    }
  }
  return [...new Set(out)];
}

export function PortGroupsEditor({ ports, groups, isDefault, busy, onSave }: Props) {
  const [draft, setDraft] = useState<PortGroup[] | null>(null); // null = not editing
  const [error, setError] = useState<Explained | null>(null);
  const portIds = ports.map((p) => p.port_id);
  const editing = draft !== null;
  const rows = draft ?? groups;
  const problems = editing ? groupProblems(rows, portIds) : [];
  const free = ungroupedPorts(ports, rows);

  const update = (i: number, patch: Partial<PortGroup>) =>
    setDraft(rows.map((g, j) => (j === i ? { ...g, ...patch } : g)));

  function addGroup() {
    const [a, b] = free;
    const src = a ?? 0;
    const dst = b ?? (src === 0 ? 1 : 0);
    setDraft([...rows, { name: `Ports ${src}→${dst}`, src, dst, bidirectional: true }]);
  }

  async function save(groupsToSave: PortGroup[] | null) {
    setError(null);
    try {
      await onSave(
        groupsToSave?.map((g) => ({ ...g, name: g.name.trim() })) ?? null,
      );
      setDraft(null);
    } catch (e) {
      setError(explainError(e));
    }
  }

  return (
    <section className="card" aria-label="Port groups">
      <div className="card-head">
        <div>
          <h2>Port groups</h2>
          <p className="card-note">
            TRex runs tests on port pairs: the source port sends, the destination port receives
            (and sends the reverse direction too when "both directions" is chosen).{" "}
            {isDefault && !editing && "Using TRex's default pairs."}
          </p>
        </div>
        <div className="row">
          {!editing ? (
            <button type="button" onClick={() => setDraft(groups)} disabled={busy}>
              Edit groups
            </button>
          ) : (
            <>
              <button type="button" onClick={addGroup} disabled={free.length < 2}>
                Add group
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy || problems.length > 0}
                onClick={() => save(rows)}
              >
                Save groups
              </button>
              <button type="button" onClick={() => setDraft(null)}>
                Cancel
              </button>
            </>
          )}
          {!isDefault && !editing && (
            <button type="button" disabled={busy} onClick={() => save(null)}>
              Reset to TRex pairs
            </button>
          )}
        </div>
      </div>

      {rows.length === 0 ? (
        <p className="muted">
          No port groups. A test needs a source and a destination port
          {ports.length < 2 ? "; this server has fewer than two ports." : "; add a group."}
        </p>
      ) : (
        <div className="table-wrap">
          <table aria-label="Port group list">
            <thead>
              <tr>
                <th>Group</th>
                <th>Source port</th>
                <th>Destination port</th>
                <th>Direction</th>
                {editing && (
                  <th>
                    <span className="sr-only">Remove</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {rows.map((g, i) =>
                editing ? (
                  <tr key={i}>
                    <td>
                      <input
                        aria-label={`Name of group ${i + 1}`}
                        value={g.name}
                        maxLength={64}
                        onChange={(e) => update(i, { name: e.target.value })}
                      />
                    </td>
                    <td>
                      <select
                        aria-label={`Source port of group ${i + 1}`}
                        value={g.src}
                        onChange={(e) => update(i, { src: Number(e.target.value) })}
                      >
                        {portIds.map((p) => (
                          <option key={p} value={p}>
                            Port {p}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <select
                        aria-label={`Destination port of group ${i + 1}`}
                        value={g.dst}
                        onChange={(e) => update(i, { dst: Number(e.target.value) })}
                      >
                        {portIds.map((p) => (
                          <option key={p} value={p}>
                            Port {p}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <select
                        aria-label={`Direction of group ${i + 1}`}
                        value={g.bidirectional ? "both" : "one"}
                        onChange={(e) => update(i, { bidirectional: e.target.value === "both" })}
                      >
                        <option value="both">Both directions</option>
                        <option value="one">Source → destination only</option>
                      </select>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="danger-outline"
                        aria-label={`Remove group ${g.name || i + 1}`}
                        onClick={() => setDraft(rows.filter((_, j) => j !== i))}
                      >
                        Remove
                      </button>
                    </td>
                  </tr>
                ) : (
                  <tr key={g.name} data-testid={`group-${g.name}`}>
                    <td>
                      <strong>{g.name}</strong>
                    </td>
                    <td>Port {g.src}</td>
                    <td>Port {g.dst}</td>
                    <td>{g.bidirectional ? "Both directions" : "Source → destination"}</td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
      {free.length > 0 && rows.length > 0 && (
        <p className="muted small">
          Not in any group: port{free.length > 1 ? "s" : ""} {free.join(", ")} (cannot send on
          their own).
        </p>
      )}
      {problems.length > 0 && (
        <ul className="error-text small" aria-label="Problems">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </section>
  );
}
