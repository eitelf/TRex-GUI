// Stop running traffic, no matter who started it (#16), on the servers shown (#18).
// TRex only accepts `stop` from a port's owner, so ports owned by someone else (the TRex
// console, another GUI, a script) are taken over after a confirmation: force-acquire, stop,
// release (done by the bridge with force=true).
import type { PortInfo, ServerState } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";

export const isActive = (p: PortInfo) => p.state === "transmitting" || p.state === "paused";

export interface StopTarget {
  server: Pick<ServerState, "id" | "name">;
  ports: number[];
  /** ports not acquired by this GUI: stopping them needs a takeover (force) */
  foreign: PortInfo[];
}

/** Running ports among `ports` of one server; null when nothing runs there. */
export function planStop(server: StopTarget["server"], ports: PortInfo[]): StopTarget | null {
  const active = ports.filter(isActive);
  if (active.length === 0) return null;
  return { server, ports: active.map((p) => p.port_id), foreign: active.filter((p) => !p.acquired) };
}

export function planStopAll(
  items: { server: StopTarget["server"]; ports: PortInfo[] }[],
): StopTarget[] {
  return items.map((i) => planStop(i.server, i.ports)).filter((t): t is StopTarget => t !== null);
}

export function StopAllButton({
  targets,
  busy,
  onStop,
}: {
  targets: StopTarget[];
  busy: boolean;
  onStop: (targets: StopTarget[]) => void;
}) {
  const count = targets.reduce((n, t) => n + t.ports.length, 0);
  const label = count ? `Stop traffic (${count} port${count > 1 ? "s" : ""})` : "Stop traffic";
  return (
    <button
      type="button"
      className="danger stop-all"
      disabled={busy || count === 0}
      title={
        count
          ? `Stops running traffic on the servers shown: ${targets
              .map((t) => `${t.server.name} port(s) ${t.ports.join(", ")}`)
              .join("; ")}`
          : "No traffic is running on the servers shown"
      }
      onClick={() => count && onStop(targets)}
    >
      ■ {label}
    </button>
  );
}

export function StopTakeoverDialog({
  targets,
  onConfirm,
  onCancel,
}: {
  targets: StopTarget[];
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const foreign = targets.flatMap((t) => t.foreign.map((p) => ({ server: t.server, port: p })));
  const owners = [...new Set(foreign.map((f) => f.port.owner ?? "nobody"))];
  const multi = new Set(targets.map((t) => t.server.id)).size > 1;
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
        {foreign.map(({ server, port }) => (
          <li key={`${server.id}-${port.port_id}`}>
            {multi ? `${server.name} · ` : ""}Port {port.port_id}: {port.state}, owner{" "}
            <strong>{port.owner ?? "nobody"}</strong>
          </li>
        ))}
      </ul>
    </ConfirmDialog>
  );
}
