import { useId, useState } from "react";

import type { PortInfo, ProfileRequest, StartRequest } from "../api/types";
import { allowed, reason, type Action } from "../lib/portRules";
import { parseTunables, TunablesError } from "../lib/tunables";
import { ProfileLibrary } from "./ProfileLibrary";

const RECENT_KEY = "trex-gui.recent-profiles";

function loadRecent(): string[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, 10) : [];
  } catch {
    return [];
  }
}

function saveRecent(list: string[]): void {
  try {
    window.localStorage.setItem(RECENT_KEY, JSON.stringify(list));
  } catch {
    /* storage unavailable */
  }
}

interface Props {
  selectedPorts: PortInfo[];
  busy: boolean;
  onLoadProfile: (req: ProfileRequest) => Promise<boolean>;
  onRemoveStreams: (ids: number[]) => void;
  onStart: (req: StartRequest) => void;
  onStop: (ids: number[]) => void;
  onPause: (ids: number[]) => void;
  onResume: (ids: number[]) => void;
  onUpdate: (ids: number[], mult: string) => void;
}

export function TrafficPanel(props: Props) {
  const { selectedPorts: sel, busy } = props;
  const ids = sel.map((p) => p.port_id);
  const listId = useId(); // unique when several servers are shown (#18)
  const [recent, setRecent] = useState<string[]>(loadRecent);
  const [path, setPath] = useState(recent[0] ?? "");
  const [tunables, setTunables] = useState("");
  const [tunablesError, setTunablesError] = useState<string | null>(null);
  const [mult, setMult] = useState("1");
  const [duration, setDuration] = useState("");
  const [force, setForce] = useState(false);

  const can = (a: Action) => !busy && allowed(a, sel, force);
  const why = (a: Action) => reason(a, sel);

  async function load() {
    let parsed;
    try {
      parsed = parseTunables(tunables);
      setTunablesError(null);
    } catch (e) {
      if (e instanceof TunablesError) {
        setTunablesError(e.message);
        return;
      }
      throw e;
    }
    const ok = await props.onLoadProfile({ path: path.trim(), ports: ids, tunables: parsed });
    if (ok) {
      const next = [path.trim(), ...recent.filter((r) => r !== path.trim())].slice(0, 10);
      setRecent(next);
      saveRecent(next);
    }
  }

  const durationValue = duration.trim() === "" ? -1 : Number(duration);
  const portsLabel = ids.length ? `port${ids.length > 1 ? "s" : ""} ${ids.join(", ")}` : "no ports";

  return (
    <section className="card" aria-label="Traffic">
      <div className="card-head">
        <h2>Traffic</h2>
        <span className="muted">Selected: {portsLabel}</span>
      </div>

      <fieldset className="group">
        <legend>Profile</legend>
        <ProfileLibrary
          selectedPath={path.trim()}
          onPick={(p) => {
            setPath(p.path);
            setTunables("");
            setTunablesError(null);
          }}
          onInsertTunables={(text) => {
            setTunables(text);
            setTunablesError(null);
          }}
        />
        <div className="form-grid">
          <label className="span-2">
            Profile file (from the library above, or any path)
            <input
              list={listId}
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder="/opt/trex/stl/udp_1pkt_simple.py"
              spellCheck={false}
            />
            <datalist id={listId}>
              {recent.map((r) => (
                <option key={r} value={r} />
              ))}
            </datalist>
            <small className="muted">
              The path is resolved on the machine running the bridge. .py profiles are executed
              there.
            </small>
          </label>
          <label className="span-2">
            Tunables (key=value, one per line)
            <textarea
              rows={2}
              value={tunables}
              onChange={(e) => setTunables(e.target.value)}
              placeholder={"pps=1000\nsize=64"}
              spellCheck={false}
              aria-invalid={tunablesError !== null}
            />
            {tunablesError && <small className="error-text">{tunablesError}</small>}
          </label>
        </div>
        <div className="row">
          <button
            type="button"
            className="primary"
            disabled={!can("loadProfile") || path.trim() === ""}
            title={why("loadProfile")}
            onClick={load}
          >
            Load profile
          </button>
          <button
            type="button"
            className="danger-outline"
            disabled={!can("removeStreams")}
            title={why("removeStreams")}
            onClick={() => props.onRemoveStreams(ids)}
          >
            Remove all streams
          </button>
        </div>
      </fieldset>

      <fieldset className="group">
        <legend>Transmit</legend>
        <div className="form-grid">
          <label>
            Multiplier
            <input
              value={mult}
              onChange={(e) => setMult(e.target.value)}
              placeholder='1, 50%, 10kpps, 1gbps'
              spellCheck={false}
            />
          </label>
          <label>
            Duration (s)
            <input
              type="number"
              min={0}
              step="any"
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
              placeholder="continuous"
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />
            Force (restart active ports)
          </label>
        </div>
        <div className="row">
          <button
            type="button"
            className="primary"
            disabled={!can("start") || mult.trim() === ""}
            title={why("start")}
            onClick={() =>
              props.onStart({ ports: ids, mult: mult.trim(), duration: durationValue, force })
            }
          >
            Start
          </button>
          <button
            type="button"
            className="danger"
            disabled={!can("stop")}
            title={why("stop")}
            onClick={() => props.onStop(ids)}
          >
            Stop
          </button>
          <button
            type="button"
            disabled={!can("pause")}
            title={why("pause")}
            onClick={() => props.onPause(ids)}
          >
            Pause
          </button>
          <button
            type="button"
            disabled={!can("resume")}
            title={why("resume")}
            onClick={() => props.onResume(ids)}
          >
            Resume
          </button>
          <button
            type="button"
            disabled={!can("update") || mult.trim() === ""}
            title={why("update")}
            onClick={() => props.onUpdate(ids, mult.trim())}
          >
            Update rate
          </button>
        </div>
      </fieldset>
    </section>
  );
}
