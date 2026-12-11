// ASTF traffic control (#8): one profile for the whole server. TRex runs the client side of
// every flow on the even ports and the server side on the odd ones, so ASTF has no port groups.
import { useId, useState } from "react";

import type { AstfStartRequest, PortInfo, ProfileRequest } from "../api/types";
import { parseTunables, TunablesError } from "../lib/tunables";
import { OpenTelemetryOption } from "./OpenTelemetryOption";
import { ProfileLibrary } from "./ProfileLibrary";

export type AstfPhase = "idle" | "loaded" | "transmitting";

/** The server's ASTF phase from its ports (all ports share one profile). */
export function astfPhase(ports: PortInfo[]): AstfPhase {
  if (ports.some((p) => p.state === "transmitting" || p.state === "paused")) return "transmitting";
  if (ports.length > 0 && ports.every((p) => p.state === "streams")) return "loaded";
  return "idle";
}

/** A positive number, or null. ASTF multipliers scale the profile's connections/s. */
export function astfMult(text: string): number | null {
  const v = Number(text.trim());
  return text.trim() !== "" && Number.isFinite(v) && v > 0 ? v : null;
}

interface Props {
  ports: PortInfo[];
  busy: boolean;
  onAcquireAll: () => void;
  onLoadProfile: (req: ProfileRequest) => Promise<boolean>;
  onClearProfile: () => void;
  onStart: (req: AstfStartRequest) => void;
  onStop: () => void;
  onUpdate: (mult: number) => void;
}

const PHASE_TEXT: Record<AstfPhase, string> = {
  idle: "no profile loaded",
  loaded: "profile loaded",
  transmitting: "traffic running",
};

export function AstfTrafficPanel(props: Props) {
  const { ports, busy } = props;
  const phase = astfPhase(ports);
  const owned = ports.length > 0 && ports.every((p) => p.acquired);
  const clientPorts = ports.filter((p) => p.port_id % 2 === 0).map((p) => p.port_id);
  const serverPorts = ports.filter((p) => p.port_id % 2 === 1).map((p) => p.port_id);
  const ids = useId();
  const [path, setPath] = useState("");
  const [tunables, setTunables] = useState("");
  const [tunablesError, setTunablesError] = useState<string | null>(null);
  const [mult, setMult] = useState("1");
  const [duration, setDuration] = useState("");
  const [latency, setLatency] = useState("0");
  const [nc, setNc] = useState(false);
  const [ipv6, setIpv6] = useState(false);

  const multValue = astfMult(mult);
  const latencyValue = Number(latency || 0);
  const latencyOk = Number.isInteger(latencyValue) && latencyValue >= 0;
  const needOwned = owned ? null : "Acquire all ports first (ASTF runs on the whole server)";

  const why = {
    load: needOwned ?? (phase === "transmitting" ? "Stop the traffic first" : undefined),
    clear: needOwned ?? (phase !== "loaded" ? "No profile loaded (or traffic running)" : undefined),
    start: needOwned ?? (phase !== "loaded" ? "Load a profile first" : undefined),
    stop: phase !== "transmitting" ? "No ASTF traffic is running" : undefined,
    update: needOwned ?? (phase !== "transmitting" ? "No ASTF traffic is running" : undefined),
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
    await props.onLoadProfile({
      path: path.trim(),
      ports: ports.map((p) => p.port_id),
      tunables: parsed,
    });
  }

  return (
    <section className="card traffic-group" aria-label="Traffic ASTF">
      <div className="card-head">
        <div>
          <h2>Traffic · ASTF (all ports)</h2>
          <p className="card-note" data-testid="astf-summary">
            Client side: port{clientPorts.length > 1 ? "s" : ""} {clientPorts.join(", ")} · server
            side: port{serverPorts.length > 1 ? "s" : ""} {serverPorts.join(", ")} ·{" "}
            {PHASE_TEXT[phase]}
          </p>
        </div>
        {!owned && (
          <button type="button" disabled={busy} onClick={props.onAcquireAll}>
            Acquire all ports
          </button>
        )}
      </div>

      <fieldset className="group">
        <legend>Profile</legend>
        <ProfileLibrary
          mode="ASTF"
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
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder="/opt/trex/astf/http_simple.py"
              spellCheck={false}
            />
            <small className="muted">
              Resolved on the machine running the bridge; ASTF profiles read their pcaps relative to
              the profile file (e.g. <code>../avl/</code>).
            </small>
          </label>
          <label className="span-2">
            Tunables (key=value, one per line)
            <textarea
              rows={2}
              value={tunables}
              onChange={(e) => setTunables(e.target.value)}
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
            disabled={busy || !!why.load || path.trim() === ""}
            title={why.load}
            onClick={load}
          >
            Load profile
          </button>
          <button
            type="button"
            className="danger-outline"
            disabled={busy || !!why.clear}
            title={why.clear}
            onClick={props.onClearProfile}
          >
            Clear profile
          </button>
        </div>
      </fieldset>

      <fieldset className="group">
        <legend>Transmit</legend>
        <div className="form-grid">
          <label>
            Multiplier
            <input
              id={`${ids}-mult`}
              inputMode="decimal"
              value={mult}
              onChange={(e) => setMult(e.target.value)}
              aria-invalid={multValue === null}
              aria-describedby={`${ids}-mult-help`}
            />
            <small className="muted" id={`${ids}-mult-help`}>
              Factor on the profile's connections per second.
            </small>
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
          <label>
            Latency (packets/s)
            <input
              type="number"
              min={0}
              step={1}
              value={latency}
              onChange={(e) => setLatency(e.target.value)}
              aria-invalid={!latencyOk}
            />
          </label>
          <label className="check">
            <input type="checkbox" checked={nc} onChange={(e) => setNc(e.target.checked)} />
            No close (don't wait for flows to end when stopping)
          </label>
          <label className="check">
            <input type="checkbox" checked={ipv6} onChange={(e) => setIpv6(e.target.checked)} />
            IPv6
          </label>
        </div>
        <div className="row">
          <button
            type="button"
            className="primary"
            disabled={busy || !!why.start || multValue === null || !latencyOk}
            title={why.start}
            onClick={() =>
              props.onStart({
                mult: multValue!,
                duration: duration.trim() === "" ? -1 : Number(duration),
                latency_pps: latencyValue,
                nc,
                ipv6,
              })
            }
          >
            Start
          </button>
          <button
            type="button"
            className="danger"
            disabled={busy || !!why.stop}
            title={why.stop}
            onClick={props.onStop}
          >
            Stop
          </button>
          <button
            type="button"
            disabled={busy || !!why.update || multValue === null}
            title={why.update}
            onClick={() => props.onUpdate(multValue!)}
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
