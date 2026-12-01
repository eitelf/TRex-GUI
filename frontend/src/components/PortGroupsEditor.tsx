// Port groups (#21, #23): TRex tests run on pairs of ports, a source and a destination. A group
// holds one or more pairs (src[i] -> dst[i]); defaults are TRex's pairs (0<->1, 2<->3, ...).
// Groups are stored per server with its entry on the GUI server (D-021).
import { useState } from "react";

import type { PortGroup, PortInfo } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { groupProblems, pairs, pairsText, ungroupedPorts } from "../lib/portGroups";
import { ErrorBanner } from "./ErrorBanner";

export { groupProblems, ungroupedPorts };

interface Props {
  ports: PortInfo[];
  /** groups in effect (stored, or TRex's default pairs) */
  groups: PortGroup[];
  /** true while no custom groups are stored (TRex's default pairs are used) */
  isDefault: boolean;
  busy: boolean;
  onSave: (groups: PortGroup[] | null) => Promise<unknown>;
}

export function PortGroupsEditor({ ports, groups, isDefault, busy, onSave }: Props) {
  const [draft, setDraft] = useState<PortGroup[] | null>(null); // null = not editing
  const [error, setError] = useState<Explained | null>(null);
  const portIds = ports.map((p) => p.port_id);
  const editing = draft !== null;
  const rows = draft ?? groups;
  const problems = editing ? groupProblems(rows, portIds) : [];
  const free = ungroupedPorts(portIds, rows);

  const setGroup = (i: number, g: PortGroup) =>
    setDraft(rows.map((x, j) => (j === i ? g : x)));

  function addGroup() {
    const [s, d] = free;
    setDraft([
      ...rows,
      { name: `Ports ${s}→${d}`, src: [s], dst: [d], bidirectional: true },
    ]);
  }

  async function save(groupsToSave: PortGroup[] | null) {
    setError(null);
    try {
      await onSave(groupsToSave?.map((g) => ({ ...g, name: g.name.trim() })) ?? null);
      setDraft(null);
    } catch (e) {
      setError(explainError(e));
    }
  }

  const portSelect = (label: string, value: number, onChange: (v: number) => void) => (
    <select aria-label={label} value={value} onChange={(e) => onChange(Number(e.target.value))}>
      {portIds.map((p) => (
        <option key={p} value={p}>
          Port {p}
        </option>
      ))}
    </select>
  );

  return (
    <section className="card" aria-label="Port groups">
      <div className="card-head">
        <div>
          <h2>Port groups</h2>
          <p className="card-note">
            TRex tests run on port pairs: the source port sends, the destination port receives
            (and sends back with "both directions"). A group holds one or more pairs and runs
            one profile.{" "}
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

      {rows.length === 0 && (
        <p className="muted">
          No port groups. A test needs a source and a destination port
          {ports.length < 2 ? "; this server has fewer than two ports." : "; add a group."}
        </p>
      )}

      {!editing && rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label="Port group list">
            <thead>
              <tr>
                <th>Group</th>
                <th>Source ports</th>
                <th>Destination ports</th>
                <th>Pairs (source → destination)</th>
                <th>Direction</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((g) => (
                <tr key={g.name} data-testid={`group-${g.name}`}>
                  <td>
                    <strong>{g.name}</strong>
                  </td>
                  <td>{g.src.join(", ")}</td>
                  <td>{g.dst.join(", ")}</td>
                  <td>{pairsText(g)}</td>
                  <td>{g.bidirectional ? "Both directions" : "Source → destination"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing &&
        rows.map((g, i) => {
          const n = i + 1;
          const pr = pairs(g);
          return (
            <fieldset key={i} className="group group-edit" aria-label={`Group ${n}`}>
              <legend>Group {n}</legend>
              <div className="row">
                <label>
                  Name
                  <input
                    aria-label={`Name of group ${n}`}
                    value={g.name}
                    maxLength={64}
                    onChange={(e) => setGroup(i, { ...g, name: e.target.value })}
                  />
                </label>
                <label>
                  Direction
                  <select
                    aria-label={`Direction of group ${n}`}
                    value={g.bidirectional ? "both" : "one"}
                    onChange={(e) => setGroup(i, { ...g, bidirectional: e.target.value === "both" })}
                  >
                    <option value="both">Both directions</option>
                    <option value="one">Source → destination only</option>
                  </select>
                </label>
                <button
                  type="button"
                  className="danger-outline"
                  aria-label={`Remove group ${g.name || n}`}
                  onClick={() => setDraft(rows.filter((_, j) => j !== i))}
                >
                  Remove group
                </button>
              </div>
              <table className="pair-table" aria-label={`Pairs of group ${n}`}>
                <thead>
                  <tr>
                    <th>Pair</th>
                    <th>Source</th>
                    <th>Destination</th>
                    <th>
                      <span className="sr-only">Remove</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {pr.map(([s, d], k) => (
                    <tr key={k}>
                      <td>{k + 1}</td>
                      <td>
                        {portSelect(`Source port of group ${n} pair ${k + 1}`, s, (v) =>
                          setGroup(i, { ...g, src: g.src.map((x, m) => (m === k ? v : x)) }),
                        )}
                      </td>
                      <td>
                        {portSelect(`Destination port of group ${n} pair ${k + 1}`, d, (v) =>
                          setGroup(i, { ...g, dst: g.dst.map((x, m) => (m === k ? v : x)) }),
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          aria-label={`Remove pair ${k + 1} of group ${n}`}
                          disabled={pr.length < 2}
                          title={
                            pr.length < 2
                              ? "A group needs at least one source and one destination port"
                              : undefined
                          }
                          onClick={() =>
                            setGroup(i, {
                              ...g,
                              src: g.src.filter((_, m) => m !== k),
                              dst: g.dst.filter((_, m) => m !== k),
                            })
                          }
                        >
                          Remove pair
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <button
                type="button"
                disabled={free.length < 2}
                title={free.length < 2 ? "Needs two ports that are in no group" : undefined}
                onClick={() =>
                  setGroup(i, { ...g, src: [...g.src, free[0]], dst: [...g.dst, free[1]] })
                }
              >
                Add pair to group {n}
              </button>
            </fieldset>
          );
        })}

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
