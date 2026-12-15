// ASTF traffic control (#8): one profile for the whole server. TRex runs the client side of
// every flow on the even ports and the server side on the odd ones, so ASTF has no port groups.
import { useId, useState } from "react";

import type { AstfStartRequest, PortInfo, ProfileRequest } from "../api/types";
import { trafficFormKey, useTrafficForm, type LoadedProfile } from "../lib/trafficForm";
import { parseTunables, TunablesError } from "../lib/tunables";
import { LoadedProfileNote } from "./LoadedProfileNote";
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

/** The ASTF form of a server; it stays until the profile is cleared (#48). */
interface AstfForm {
  path: string;
  tunables: string;
  mult: string;
  duration: string;
  latency: string;
  nc: boolean;
  ipv6: boolean;
  loaded: LoadedProfile | null;
}

const ASTF_DEFAULTS: AstfForm = {
  path: "",
  tunables: "",
  mult: "1",
  duration: "",
  latency: "0",
  nc: false,
  ipv6: false,
  loaded: null,
};

interface Props {
  /** the server: the form is kept per server (#48) */
  serverId: string;
  ports: PortInfo[];
  busy: boolean;
  onAcquireAll: () => void;
  onLoadProfile: (req: ProfileRequest) => Promise<boolean>;
  onClearProfile: () => Promise<boolean>;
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
  const [tunablesError, setTunablesError] = useState<string | null>(null);
  const [form, update, reset] = useTrafficForm(
    trafficFormKey(props.serverId, "astf"),
    ASTF_DEFAULTS,
  );
  const { path, tunables, mult, duration, latency, nc, ipv6 } = form;
  const setPath = (v: string) => update({ path: v });
  const setTunables = (v: string) => update({ tunables: v });
  const setMult = (v: string) => update({ mult: v });
  const setDuration = (v: string) => update({ duration: v });
  const setLatency = (v: string) => update({ latency: v });
  const setNc = (v: boolean) => update({ nc: v });
  const setIpv6 = (v: boolean) => update({ ipv6: v });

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
    const ok = await props.onLoadProfile({
      path: path.trim(),
      ports: ports.map((p) => p.port_id),
      tunables: parsed,
    });
    if (ok) update({ loaded: { path: path.trim(), tunables: tunables.trim() } });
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
            onClick={() => {
              const before = form;
              void props.onClearProfile().then((ok) => {
                if (ok) reset(ASTF_DEFAULTS, before); // the unload: the form starts again (#48)
              });
            }}
          >
            Clear profile
          </button>
        </div>
        <LoadedProfileNote loaded={form.loaded} onTrex={phase !== "idle"} testId="loaded-astf" />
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
