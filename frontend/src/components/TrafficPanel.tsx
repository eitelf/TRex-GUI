import { useId, useState } from "react";

import type { PortGroup, PortInfo, ProfileRequest, StartRequest } from "../api/types";
import { groupDirections, groupPortIds, pairsText, txPorts } from "../lib/portGroups";
import { allowed, reason, type Action } from "../lib/portRules";
import { trafficFormKey, useTrafficForm, type LoadedProfile } from "../lib/trafficForm";
import { parseTunables, TunablesError } from "../lib/tunables";
import { LoadedProfileNote } from "./LoadedProfileNote";
import { OpenTelemetryOption } from "./OpenTelemetryOption";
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

export { groupDirections, txPorts };

/** The form of one port group; it stays until the streams are removed (#48). */
interface StlForm {
  path: string;
  tunables: string;
  mult: string;
  duration: string;
  force: boolean;
  loaded: LoadedProfile | null;
}

interface Props {
  /** the server: the form is kept per server and port group (#48) */
  serverId: string;
  /** traffic always runs on a port group (source + destination), never on one port (#21) */
  group: PortGroup;
  /** all ports of the server */
  ports: PortInfo[];
  /** manual port names (#25) */
  names?: Record<number, string>;
  busy: boolean;
  onAcquire: (ids: number[]) => void;
  onLoadProfile: (req: ProfileRequest) => Promise<boolean>;
  onRemoveStreams: (ids: number[]) => Promise<boolean>;
  onStart: (req: StartRequest) => void;
  onStop: (ids: number[]) => void;
  onPause: (ids: number[]) => void;
  onResume: (ids: number[]) => void;
  onUpdate: (ids: number[], mult: string) => void;
}

export function TrafficPanel(props: Props) {
  const { group, ports, busy } = props;
  const groupIds = groupPortIds(group);
  const named = (ids: number[]) =>
    ids.map((id) => (props.names?.[id] ? `${id} (${props.names[id]})` : `${id}`)).join(", ");
  const groupPorts = ports.filter((p) => groupIds.includes(p.port_id));
  const missing = groupIds.filter((id) => !ports.some((p) => p.port_id === id));
  const ids = txPorts(group); // ports that transmit
  const tx = ports.filter((p) => ids.includes(p.port_id));
  const owned = missing.length === 0 && groupPorts.every((p) => p.acquired);
  const listId = useId(); // unique when several servers are shown (#18)
  const [recent, setRecent] = useState<string[]>(loadRecent);
  const [tunablesError, setTunablesError] = useState<string | null>(null);
  const defaults: StlForm = {
    path: recent[0] ?? "",
    tunables: "",
    mult: "1",
    duration: "",
    force: false,
    loaded: null,
  };
  const [form, update, reset] = useTrafficForm(
    trafficFormKey(props.serverId, `stl.${group.name}`),
    defaults,
  );
  const { path, tunables, mult, duration, force } = form;
  const setPath = (v: string) => update({ path: v });
  const setTunables = (v: string) => update({ tunables: v });
  const setMult = (v: string) => update({ mult: v });
  const setDuration = (v: string) => update({ duration: v });
  const setForce = (v: boolean) => update({ force: v });
  const onTrex = !groupPorts.every((p) => p.state === "idle");

  // Stop works on any running port of the group (#16); everything else needs both ports
  const targets = (a: Action) =>
    a === "loadProfile" || a === "removeStreams" || a === "stop" ? groupPorts : tx;
  const can = (a: Action) =>
    !busy && (a === "stop" || owned) && allowed(a, targets(a), force);
  const why = (a: Action) => {
    if (a !== "stop" && !owned)
      return `Acquire all ports of the group first (${groupIds.map((id) => `port ${id}`).join(", ")})`;
    return reason(a, targets(a));
  };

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
    const ok = await props.onLoadProfile({
      path: path.trim(),
      ports: ids,
      tunables: parsed,
      directions: groupDirections(group),
    });
    if (ok) {
      update({ loaded: { path: path.trim(), tunables: tunables.trim() } });
      const next = [path.trim(), ...recent.filter((r) => r !== path.trim())].slice(0, 10);
      setRecent(next);
      saveRecent(next);
    }
  }

  const durationValue = duration.trim() === "" ? -1 : Number(duration);
  const stateOf = (id: number) => ports.find((p) => p.port_id === id)?.state ?? "missing";

  if (missing.length > 0) {
    return (
      <section className="card" aria-label={`Traffic ${group.name}`}>
        <h2>Traffic · {group.name}</h2>
        <p className="error-text">
          Port {missing.join(", ")} of this group does not exist on the server; edit the port
          groups.
        </p>
      </section>
    );
  }

  return (
    <section className="card traffic-group" aria-label={`Traffic ${group.name}`}>
      <div className="card-head">
        <div>
          <h2>Traffic · {group.name}</h2>
          <p className="card-note" data-testid={`group-summary-${group.name}`}>
            Source {named(group.src)} → destination {named(group.dst)} (pairs{" "}
            {pairsText(group)}) ·{" "}
            {group.bidirectional ? "both directions" : "one direction (source → destination)"} ·{" "}
            {groupIds.map((id) => `port ${id} ${stateOf(id)}`).join(", ")}
          </p>
        </div>
        {!owned && (
          <button type="button" disabled={busy} onClick={() => props.onAcquire(groupIds)}>
            Acquire group
          </button>
        )}
      </div>

      <fieldset className="group">
        <legend>Profile</legend>
        <ProfileLibrary
          mode="STL"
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
            onClick={() => {
              const before = form;
              void props.onRemoveStreams(groupIds).then((ok) => {
                if (ok) reset(defaults, before); // the unload: the form starts again (#48)
              });
            }}
          >
            Remove all streams
          </button>
        </div>
        <LoadedProfileNote loaded={form.loaded} onTrex={onTrex} testId={`loaded-${group.name}`} />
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
            onClick={() => props.onStop(groupIds)}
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
        {/* below the buttons: it is about what happens after Start, not a stream setting (#44) */}
        <OpenTelemetryOption />
      </fieldset>
    </section>
  );
}
