// Host network from DHCP (#50): the IP addresses of the TRex host per interface (from the
// helper trex-host-netinfo on the host) and, per TRex port, if TRex can send with the host's
// address of the same interface. "Use" gives the port that address and the DHCP gateway.
import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { HostInterface, HostNetworkView, PortHostIp, PortInfo, ServerState } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

const WIKI_HELPER =
  "https://github.com/eitelf/TRex-GUI/wiki/Install-TRex#step-7-optional-install-the-host-network-helper";

function addresses(i: HostInterface): string {
  return i.ipv4.length ? i.ipv4.map((a) => `${a.address}/${a.prefix}`).join(", ") : "—";
}

function dhcpText(i: HostInterface): string {
  if (!i.dhcp) return i.ipv4.some((a) => a.dynamic) ? "yes" : "—";
  const lease = i.dhcp.lease_time ? ` · lease ${Math.round(i.dhcp.lease_time / 60)} min` : "";
  return `from ${i.dhcp.server ?? "?"}${lease}`;
}

/** Why "Use" is not possible now; undefined = possible. */
function blocked(v: PortHostIp, port: PortInfo | undefined, dst: string): string | undefined {
  if (!v.usable || !v.ipv4) return v.reason;
  if (!port) return "Connect to TRex first";
  if (!port.acquired) return `Acquire port ${v.port_id} first`;
  if (port.state === "transmitting" || port.state === "paused") return "Stop the traffic first";
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(dst.trim())) return "Give the next hop (gateway) address";
  return undefined;
}

function PortRow({
  v,
  port,
  busy,
  onUse,
}: {
  v: PortHostIp;
  port: PortInfo | undefined;
  busy: boolean;
  onUse: (v: PortHostIp, dst: string) => void;
}) {
  const [dst, setDst] = useState(v.gateway ?? "");
  const why = blocked(v, port, dst);
  return (
    <tr data-testid={`host-ip-port-${v.port_id}`}>
      <td>port {v.port_id}</td>
      <td>{v.interface ?? "—"}</td>
      <td>{v.ipv4 ? `${v.ipv4}/${v.prefix}` : "—"}</td>
      <td>
        <span className={`pill ${v.usable ? "ok" : "warn"}`}>
          {v.usable ? "✔ usable" : "✖ not usable"}
        </span>{" "}
        {v.in_use && <span className="pill ok">in use</span>}
        <div className="small muted">{v.reason}</div>
        {v.warnings.map((w) => (
          <div key={w} className="small error-text">
            ▲ {w}
          </div>
        ))}
      </td>
      <td>
        {v.usable && (
          <div className="row">
            <label className="small">
              Next hop
              <input
                value={dst}
                onChange={(e) => setDst(e.target.value)}
                size={15}
                aria-label={`Next hop for port ${v.port_id}`}
                spellCheck={false}
              />
            </label>
            <button
              type="button"
              disabled={busy || why !== undefined}
              title={why ?? `Port ${v.port_id}: IPv4 ${v.ipv4}, next hop ${dst}`}
              onClick={() => onUse(v, dst.trim())}
            >
              Use for port {v.port_id}
            </button>
          </div>
        )}
      </td>
    </tr>
  );
}

export function HostNetworkCard({
  server,
  ports,
  onPortsChanged,
}: {
  server: ServerState;
  ports: PortInfo[];
  onPortsChanged: () => void;
}) {
  const [view, setView] = useState<HostNetworkView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const portKey = ports.map((p) => `${p.port_id}:${p.src_ipv4}:${p.acquired}`).join(",");

  async function load() {
    try {
      setView((await api.server(server.id).hostNetwork()) ?? null);
      setError(null);
    } catch (e) {
      setError(explainError(e));
    }
  }

  // again when the connection or a port (address, owner) changes
  useEffect(() => {
    let live = true;
    api
      .server(server.id)
      .hostNetwork()
      .then(
        (v) => {
          if (!live) return;
          setView(v ?? null);
          setError(null);
        },
        (e: unknown) => live && setError(explainError(e)),
      );
    return () => {
      live = false;
    };
  }, [server.id, server.connected, portKey]);

  async function use(v: PortHostIp, dst: string) {
    setBusy(true);
    setError(null);
    try {
      await api.server(server.id).setPortIpv4(v.port_id, v.ipv4!, dst);
      onPortsChanged();
      await load();
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
    }
  }

  const net = view?.network;
  const verdicts = view?.ports ?? [];
  return (
    <section className="card" aria-label={`Host network ${server.name}`}>
      <div className="card-head">
        <h2>Host network (DHCP) · {server.name}</h2>
        <button type="button" disabled={busy} onClick={() => void load()}>
          Refresh
        </button>
      </div>
      <p className="muted small">
        The IP addresses of the TRex host per interface, from its DHCP leases. On a Linux
        interface (af_packet) port, TRex can send with the address that the host got by DHCP: the
        switches and Catalyst Center then see a client with a DHCP address.
      </p>
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
      {net && !net.available && (
        <p className="error-text" data-testid={`host-network-missing-${server.name}`}>
          {net.error}{" "}
          <a href={WIKI_HELPER} target="_blank" rel="noopener noreferrer">
            How to install the helper
          </a>
        </p>
      )}
      {net?.available && (
        <>
          {net.stale && (
            <p className="error-text">
              The data is from {new Date((net.collected_at ?? 0) * 1000).toLocaleString()}: the
              helper on the host may not run (trex-host-netinfo.timer).
            </p>
          )}
          <div className="table-wrap">
            <table aria-label={`Host interfaces ${server.name}`}>
              <thead>
                <tr>
                  <th>Interface</th>
                  <th>MAC</th>
                  <th>IPv4</th>
                  <th>DHCP</th>
                  <th>Gateway</th>
                  <th>NTP (DHCP)</th>
                </tr>
              </thead>
              <tbody>
                {net.interfaces.map((i) => (
                  <tr key={i.name} data-testid={`host-if-${i.name}`}>
                    <td>
                      {i.name} <span className="muted small">{i.state ?? ""}</span>
                    </td>
                    <td>{i.mac ?? "—"}</td>
                    <td>{addresses(i)}</td>
                    <td>{dhcpText(i)}</td>
                    <td>{i.gateway ?? "—"}</td>
                    <td>{i.dhcp?.ntp_servers.join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>TRex ports: send with the host's address?</h3>
          {verdicts.length === 0 ? (
            <p className="muted">Connect to TRex to see the TRex ports.</p>
          ) : (
            <div className="table-wrap">
              <table aria-label={`TRex ports and host addresses ${server.name}`}>
                <thead>
                  <tr>
                    <th>TRex port</th>
                    <th>Interface</th>
                    <th>Host IPv4</th>
                    <th>For TRex traffic</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {verdicts.map((v) => (
                    <PortRow
                      key={`${v.port_id}-${v.ipv4}-${v.gateway}`}
                      v={v}
                      port={ports.find((p) => p.port_id === v.port_id)}
                      busy={busy}
                      onUse={(x, dst) => void use(x, dst)}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="muted small">
            "Use" sets the port to L3 mode: its own address and the next hop, which TRex finds with
            ARP. The streams of a profile keep their own IP addresses: to send from the host's
            address, the profile must use it (for example as a tunable). Linux also gets the
            packets sent to this address and answers them (for example ICMP port unreachable).
          </p>
        </>
      )}
    </section>
  );
}
