// ASTF telemetry (#8): client/server flow counters and latency, shown instead of the pg_id
// card on ASTF servers. Client side = even ports, server side = odd ports.
import type { AstfSide, AstfStats } from "../api/types";
import { formatCount, formatRate, formatUsec } from "../lib/format";

const ROWS: { label: string; get: (s: AstfSide) => string; client?: string; server?: string }[] = [
  { label: "Active flows", get: (s) => formatCount(Math.round(s.active_flows)) },
  { label: "Established flows", get: (s) => formatCount(Math.round(s.established_flows)) },
  {
    label: "Connections",
    client: "opened",
    server: "accepted",
    get: (s) => formatCount(s.connects),
  },
  { label: "Closed", get: (s) => formatCount(s.closed) },
  { label: "TX bytes", get: (s) => formatCount(s.tx_bytes) },
  { label: "RX bytes", get: (s) => formatCount(s.rx_bytes) },
  { label: "TX rate (L7)", get: (s) => formatRate(s.tx_l7_bps, "bps") },
  { label: "RX rate (L7)", get: (s) => formatRate(s.rx_l7_bps, "bps") },
];

/** Connections/s: one decimal below 1000 ("5.3"), scaled above ("12.40 k"). */
export function formatCps(v: number): string {
  return v < 1000 ? v.toFixed(1) : formatRate(v, "").trim();
}

const STATE_TEXT: Record<AstfStats["profile_state"], string> = {
  idle: "no profile loaded",
  loaded: "profile loaded, not running",
  transmitting: "running",
  busy: "starting or stopping",
};

export function AstfFlowsCards({ stats }: { stats: AstfStats | null }) {
  if (!stats) {
    return (
      <section className="card telemetry-card" aria-label="Flows (ASTF)">
        <h3 className="card-title">Flows (ASTF)</h3>
        <p className="muted">Waiting for the first ASTF sample…</p>
      </section>
    );
  }
  const errors = [
    ...Object.entries(stats.client.errors).map(([k, v]) => ["Client", k, v] as const),
    ...Object.entries(stats.server.errors).map(([k, v]) => ["Server", k, v] as const),
  ];
  return (
    <>
      <section className="card telemetry-card" aria-label="Flows (ASTF)">
        <div className="card-head">
          <div>
            <h3 className="card-title">Flows (ASTF)</h3>
            <p className="card-note">
              Client side runs on the even ports, server side on the odd ones. Counters since the
              last Start or Clear counters; rates are current.
            </p>
          </div>
        </div>
        <div className="tiles" data-testid="astf-tiles">
          <div className="tile">
            <div className="tile-label">Connections/s</div>
            <div className="tile-value">{formatCps(stats.cps)}</div>
            <div className="tile-sub">expected {formatCps(stats.expected_cps)}</div>
          </div>
          <div className="tile">
            <div className="tile-label">Profile</div>
            <div className="tile-value">{STATE_TEXT[stats.profile_state]}</div>
          </div>
          <div className="tile">
            <div className="tile-label">Errors and drops</div>
            <div className={`tile-value${errors.length ? " bad-text" : ""}`}>
              {formatCount(errors.reduce((n, e) => n + e[2], 0))}
            </div>
          </div>
        </div>
        <div className="table-wrap">
          <table className="num" aria-label="ASTF flow counters">
            <thead>
              <tr>
                <th>Counter</th>
                <th>Client</th>
                <th>Server</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.label} data-testid={`astf-${r.label}`}>
                  <td>{r.label}</td>
                  <td>
                    {r.get(stats.client)}
                    {r.client && <span className="muted small"> {r.client}</span>}
                  </td>
                  <td>
                    {r.get(stats.server)}
                    {r.server && <span className="muted small"> {r.server}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {errors.length > 0 && (
          <div className="table-wrap">
            <table className="num" aria-label="ASTF errors">
              <caption>Errors and drops (TRex counter names)</caption>
              <thead>
                <tr>
                  <th>Side</th>
                  <th>Counter</th>
                  <th>Count</th>
                </tr>
              </thead>
              <tbody>
                {errors.map(([side, k, v]) => (
                  <tr key={`${side}-${k}`}>
                    <td>{side}</td>
                    <td>
                      <code>{k}</code>
                    </td>
                    <td className="bad-text">{formatCount(v)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card telemetry-card" aria-label="Latency (ASTF)">
        <div className="card-head">
          <div>
            <h3 className="card-title">Latency (ASTF)</h3>
            <p className="card-note">
              Measured with TRex's latency packets when Start sets a latency rate (packets/s).
            </p>
          </div>
        </div>
        {stats.latency.length === 0 ? (
          <p className="muted">No latency measured: set Latency (packets/s) when starting.</p>
        ) : (
          <div className="table-wrap">
            <table className="num" aria-label="ASTF latency">
              <thead>
                <tr>
                  <th>Port</th>
                  <th>TX pkts</th>
                  <th>RX pkts</th>
                  <th>Min</th>
                  <th>Avg</th>
                  <th>Max</th>
                  <th>Jitter</th>
                  <th>Seq errors</th>
                </tr>
              </thead>
              <tbody>
                {stats.latency.map((l) => (
                  <tr key={l.port} data-testid={`astf-latency-${l.port}`}>
                    <td>{l.port}</td>
                    <td>{formatCount(l.tx_pkts)}</td>
                    <td>{formatCount(l.rx_pkts)}</td>
                    <td>{l.rx_pkts ? formatUsec(l.min_usec) : "—"}</td>
                    <td>{l.rx_pkts ? formatUsec(l.avg_usec) : "—"}</td>
                    <td>{l.rx_pkts ? formatUsec(l.max_usec) : "—"}</td>
                    <td>{l.rx_pkts ? formatUsec(l.jitter_usec) : "—"}</td>
                    <td className={l.seq_errors ? "bad-text" : undefined}>
                      {formatCount(l.seq_errors)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
