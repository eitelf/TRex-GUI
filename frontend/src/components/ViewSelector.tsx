// Header control (#18): which connected server(s) the pages show. One by default; with
// "Multiple" the user picks several servers to show side by side.
import type { ServerState } from "../api/types";
import type { ViewPrefs } from "../lib/view";

interface Props {
  connected: ServerState[];
  prefs: ViewPrefs;
  shown: string[];
  onChange: (prefs: ViewPrefs) => void;
}

export function ViewSelector({ connected, prefs, shown, onChange }: Props) {
  if (connected.length === 0) {
    return <span className="pill">No server connected</span>;
  }
  const toggle = (id: string) => {
    const next = shown.includes(id) ? shown.filter((x) => x !== id) : [...shown, id];
    if (next.length > 0) onChange({ ...prefs, shown: next });
  };
  return (
    <div className="view-selector" role="group" aria-label="Servers shown">
      {!prefs.multi ? (
        <label className="inline">
          <span className="sr-only">Server shown</span>
          <select
            aria-label="Server shown"
            value={shown[0]}
            onChange={(e) => onChange({ ...prefs, primary: e.target.value })}
          >
            {connected.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · {s.info?.version ?? ""}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <span className="chips">
          {connected.map((s) => (
            <label key={s.id} className="chip-check">
              <input
                type="checkbox"
                checked={shown.includes(s.id)}
                onChange={() => toggle(s.id)}
                aria-label={`Show ${s.name}`}
              />
              {s.name}
            </label>
          ))}
        </span>
      )}
      {connected.length > 1 && (
        <label className="inline">
          <input
            type="checkbox"
            checked={prefs.multi}
            onChange={(e) =>
              onChange({
                ...prefs,
                multi: e.target.checked,
                shown: e.target.checked ? (prefs.shown.length ? prefs.shown : shown) : prefs.shown,
                primary: shown[0] ?? prefs.primary,
              })
            }
          />
          Multiple servers
        </label>
      )}
    </div>
  );
}
