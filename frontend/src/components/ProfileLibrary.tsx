// Profile library (#15): TRex's bundled example profiles plus custom folders, listed by the
// bridge without executing them. Picking one fills the profile path; its declared tunables
// are shown with a one-click "insert defaults".
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "../api/client";
import type { ProfileCatalog, ProfileInfo, Tunable } from "../api/types";
import { explainError } from "../lib/errors";

interface Props {
  selectedPath: string;
  onPick: (profile: ProfileInfo) => void;
  onInsertTunables: (text: string) => void;
  /** list only profiles for this TRex mode (#8); profiles of unknown mode are always shown */
  mode?: "STL" | "ASTF";
}

export function tunablesText(tunables: Tunable[]): string {
  return tunables
    .filter((t) => t.required || (t.default !== null && t.default !== ""))
    .map((t) => `${t.name}=${t.default ?? ""}`)
    .join("\n");
}

export function filterProfiles(profiles: ProfileInfo[], source: string, query: string) {
  const q = query.trim().toLowerCase();
  return profiles.filter(
    (p) =>
      (source === "all" || p.source === source) &&
      (!q ||
        p.name.toLowerCase().includes(q) ||
        (p.description ?? "").toLowerCase().includes(q)),
  );
}

function groupLabel(p: ProfileInfo): string {
  return p.folder ? `${p.source} › ${p.folder}` : p.source;
}

/** Profiles a server in ``mode`` can run (unknown mode: shown, the server has the last say). */
export function forMode(profiles: ProfileInfo[], mode?: "STL" | "ASTF"): ProfileInfo[] {
  return mode ? profiles.filter((p) => p.mode === mode || p.mode === null) : profiles;
}

export function ProfileLibrary({ selectedPath, onPick, onInsertTunables, mode }: Props) {
  const [catalog, setCatalog] = useState<ProfileCatalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState("all");
  const [query, setQuery] = useState("");

  const load = useCallback(() => {
    api
      .profiles()
      .then((c) => {
        setCatalog(c);
        setError(null);
      })
      .catch((e) => setError(explainError(e).detail));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const usable = useMemo(() => forMode(catalog?.profiles ?? [], mode), [catalog, mode]);
  const shown = useMemo(() => filterProfiles(usable, source, query), [usable, source, query]);
  const groups = useMemo(() => {
    const m = new Map<string, ProfileInfo[]>();
    for (const p of shown) {
      const g = groupLabel(p);
      if (!m.has(g)) m.set(g, []);
      m.get(g)!.push(p);
    }
    return [...m.entries()];
  }, [shown]);
  const selected = usable.find((p) => p.path === selectedPath) ?? null;

  if (error) {
    return (
      <p className="error-text" role="alert">
        Profile library unavailable: {error}{" "}
        <button type="button" onClick={load}>
          Retry
        </button>
      </p>
    );
  }
  if (!catalog) return <p className="muted">Loading profile library…</p>;

  const problems = catalog.sources.filter((s) => s.error);
  const count = (label: string) => usable.filter((p) => p.source === label).length;
  // a source with nothing for this mode (e.g. TRex's astf/ on an STL server) is left out
  const sources = catalog.sources.filter((s) => s.error || count(s.label) > 0);
  return (
    <div className="library">
      <div className="row">
        <label className="inline">
          Library
          <select aria-label="Profile source" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="all">All sources ({usable.length})</option>
            {sources.map((s) => (
              <option key={s.label} value={s.label}>
                {s.label} ({count(s.label)})
              </option>
            ))}
          </select>
        </label>
        <input
          type="search"
          aria-label="Search profiles"
          placeholder="Search name or description…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="button" onClick={load} title="Rescan the profile folders">
          Refresh
        </button>
      </div>
      {usable.length === 0 ? (
        <p className="muted">
          No {mode ? `${mode} ` : ""}profiles found. The TRex examples are read from the{" "}
          <code>{mode === "ASTF" ? "astf/" : "stl/"}</code> folder of the TRex release in
          TREX_CLIENT_PATH; add your own folders with --profile-dir.
        </p>
      ) : (
        <select
          className="library-list"
          aria-label="Profile library"
          size={9}
          value={selected?.path ?? ""}
          onChange={(e) => {
            const p = usable.find((x) => x.path === e.target.value);
            if (p) onPick(p);
          }}
        >
          {/* keeps the list unselected (instead of highlighting the first entry) */}
          <option value="" hidden disabled />
          {groups.map(([label, items]) => (
            <optgroup key={label} label={label}>
              {items.map((p) => (
                <option key={p.path} value={p.path} title={p.description ?? p.name}>
                  {p.name.split("/").pop()}
                  {p.description ? ` — ${p.description.slice(0, 70)}` : ""}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      )}
      {shown.length === 0 && usable.length > 0 && (
        <p className="muted">No profile matches the filter.</p>
      )}
      {problems.map((s) => (
        <p key={s.label} className="muted">
          {s.label}: {s.error} ({s.path})
        </p>
      ))}
      {selected && (
        <div className="profile-details" aria-label="Selected profile">
          <div>
            <strong>{selected.name}</strong> <span className="tag">{selected.kind}</span>{" "}
            <span className="muted">{selected.source}</span>
          </div>
          {selected.description && <p className="muted">{selected.description}</p>}
          {selected.tunables.length > 0 ? (
            <>
              <table className="tunables" aria-label="Tunables">
                <thead>
                  <tr>
                    <th>Tunable</th>
                    <th>Default</th>
                    <th>Values</th>
                    <th>Help</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.tunables.map((t) => (
                    <tr key={t.name}>
                      <td>
                        <code>{t.name}</code>
                        {t.required && <span className="tag">required</span>}
                      </td>
                      <td>{t.default ?? "—"}</td>
                      <td>{t.choices?.join(", ") ?? t.type ?? ""}</td>
                      <td className="msg">{t.help ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <button type="button" onClick={() => onInsertTunables(tunablesText(selected.tunables))}>
                Insert defaults into tunables
              </button>
            </>
          ) : (
            <p className="muted">No tunables declared.</p>
          )}
        </div>
      )}
    </div>
  );
}
