// Stop any running traffic on the connected TRex, no matter who started it (#16).
// TRex only accepts `stop` from a port's owner, so ports owned by someone else (the TRex
// console, another GUI, a script) are taken over after a confirmation: force-acquire, stop,
// release (done by the bridge with force=true).
import type { PortInfo } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";

export const isActive = (p: PortInfo) => p.state === "transmitting" || p.state === "paused";

export interface StopPlan {
  ports: number[];
  /** ports not acquired by this session: stopping them needs a takeover (force) */
  foreign: PortInfo[];
}

/** Active ports among `ports`; null when nothing is running there. */
export function planStop(ports: PortInfo[]): StopPlan | null {
  const active = ports.filter(isActive);
  if (active.length === 0) return null;
  return { ports: active.map((p) => p.port_id), foreign: active.filter((p) => !p.acquired) };
}

export function StopAllButton({
  ports,
  busy,
  onStop,
}: {
  ports: PortInfo[];
  busy: boolean;
  onStop: (plan: StopPlan) => void;
}) {
  const plan = planStop(ports);
  const label = plan
    ? `Stop traffic (${plan.ports.length} port${plan.ports.length > 1 ? "s" : ""})`
    : "Stop traffic";
  return (
    <button
      type="button"
      className="danger stop-all"
      disabled={busy || plan === null}
      title={
        plan
          ? `Stops all running traffic on the server: port(s) ${plan.ports.join(", ")}`
          : "No traffic is running on the server"
      }
      onClick={() => plan && onStop(plan)}
    >
      ■ {label}
    </button>
  );
}

export function StopTakeoverDialog({
  plan,
  onConfirm,
  onCancel,
}: {
  plan: StopPlan;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const owners = [...new Set(plan.foreign.map((p) => p.owner ?? "nobody"))];
  return (
    <ConfirmDialog
      title="Stop traffic started by someone else?"
      confirmLabel="Take over and stop"
      onConfirm={onConfirm}
      onCancel={onCancel}
    >
      <p>
        TRex only lets a port&apos;s owner stop it. These ports are owned by{" "}
        <strong>{owners.join(", ")}</strong>; the GUI will take them over, stop the traffic and
        release them again. Their owner loses control of them.
      </p>
      <ul>
        {plan.foreign.map((p) => (
          <li key={p.port_id}>
            Port {p.port_id}: {p.state}, owner <strong>{p.owner ?? "nobody"}</strong>
          </li>
        ))}
      </ul>
    </ConfirmDialog>
  );
}
