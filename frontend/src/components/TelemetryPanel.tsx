// Live telemetry dashboard (#9): global stat tiles, TX/RX throughput charts, per-port
// counters, and per-pg_id flow/latency statistics when the loaded streams use them.
import { useMemo, useState } from "react";

import type { PgidStats, PortStats, StatsSnapshot } from "../api/types";
import { formatCount, formatRate, formatRateShort, formatUsec } from "../lib/format";
import { LineChart, type Sample, type Series } from "./LineChart";

type Scope = "total" | `${number}`;
type Layer = "l1" | "l2";

const WINDOWS = [
  { sec: 60, label: "1 min" },
  { sec: 300, label: "5 min" },
  { sec: 600, label: "10 min" },
];

const SERIES: Series[] = [
  { key: "tx", label: "TX", color: "var(--series-1)" },
  { key: "rx", label: "RX", color: "var(--series-2)" },
];

interface Props {
  stats: StatsSnapshot | null;
  history: StatsSnapshot[];
  pgids: PgidStats | null;
  onClearStats: () => void;
  busy: boolean;
}

function pick(s: StatsSnapshot, scope: Scope): PortStats | undefined {
  return scope === "total" ? s.total : s.ports[scope];
}

export function toSamples(history: StatsSnapshot[], scope: Scope, layer: Layer) {
  const bps: Sample[] = [];
  const pps: Sample[] = [];
  for (const s of history) {
    const p = pick(s, scope);
    if (!p) continue;
    bps.push({
      t: s.timestamp,
      values: layer === "l1" ? { tx: p.tx_bps_l1, rx: p.rx_bps_l1 } : { tx: p.tx_bps, rx: p.rx_bps },
    });
    pps.push({ t: s.timestamp, values: { tx: p.tx_pps, rx: p.rx_pps } });
  }
  return { bps, pps };
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  );
}

export function TelemetryPanel({ stats, history, pgids, onClearStats, busy }: Props) {
  const [scope, setScope] = useState<Scope>("total");
  const [layer, setLayer] = useState<Layer>("l1");
  const [windowSec, setWindowSec] = useState(60);
  const [frozen, setFrozen] = useState<{ history: StatsSnapshot[]; now: number } | null>(null);

  const shown = frozen?.history ?? history;
  // Time axis is anchored to the newest server sample (not the browser clock).
  const now = frozen?.now ?? stats?.timestamp ?? 0;
  const { bps, pps } = useMemo(() => toSamples(shown, scope, layer), [shown, scope, layer]);
  const portIds = stats ? Object.keys(stats.ports).sort((a, b) => Number(a) - Number(b)) : [];
  const g = stats?.global;
  const t = stats?.total;
  const l1 = layer === "l1";

  return (
    <section className="card" aria-label="Telemetry">
      <div className="card-head">
        <h2>Telemetry</h2>
        <div className="row">
          <label className="inline">
            Scope
            <select value={scope} onChange={(e) => setScope(e.target.value as Scope)}>
              <option value="total">All ports</option>
              {portIds.map((id) => (
                <option key={id} value={id}>
                  Port {id}
                </option>
              ))}
            </select>
          </label>
          <label className="inline">
            Bit rate
            <select value={layer} onChange={(e) => setLayer(e.target.value as Layer)}>
              <option value="l1">L1 (on the wire)</option>
              <option value="l2">L2 (frames)</option>
            </select>
          </label>
          <label className="inline">
            Window
            <select value={windowSec} onChange={(e) => setWindowSec(Number(e.target.value))}>
              {WINDOWS.map((w) => (
                <option key={w.sec} value={w.sec}>
                  {w.label}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            aria-pressed={frozen !== null}
            onClick={() =>
              setFrozen(frozen ? null : { history, now: stats?.timestamp ?? 0 })
            }
          >
            {frozen ? "Resume charts" : "Pause charts"}
          </button>
          <button type="button" onClick={onClearStats} disabled={busy}>
            Clear counters
          </button>
        </div>
      </div>

      {!stats ? (
        <p className="muted">Waiting for the first statistics sample…</p>
      ) : (
        <>
          <div className="tiles">
            <Tile label="TX rate" value={formatRate(l1 ? t!.tx_bps_l1 : t!.tx_bps, "bps")} sub={formatRate(t!.tx_pps, "pps")} />
            <Tile label="RX rate" value={formatRate(l1 ? t!.rx_bps_l1 : t!.rx_bps, "bps")} sub={formatRate(t!.rx_pps, "pps")} />
            <Tile label="CPU utilization" value={`${(g!.cpu_util ?? 0).toFixed(1)} %`} sub={`RX core ${(g!.rx_cpu_util ?? 0).toFixed(1)} %`} />
            <Tile label="RX drop rate" value={formatRate(g!.rx_drop_bps ?? 0, "bps")} sub={`queue full ${formatCount(g!.queue_full ?? 0)}`} />
            <Tile label="Errors" value={formatCount(t!.oerrors + t!.ierrors)} sub={`TX ${formatCount(t!.oerrors)} · RX ${formatCount(t!.ierrors)}`} />
          </div>

          {frozen && (
            <p className="muted" role="status">
              Charts paused at {new Date(frozen.now * 1000).toLocaleTimeString()}; numbers
              below stay live.
            </p>
          )}
          <div className="charts">
            <LineChart
              title={`Bit rate (${l1 ? "L1" : "L2"}) · ${scope === "total" ? "all ports" : `port ${scope}`}`}
              series={SERIES}
              samples={bps}
              windowSec={windowSec}
              now={now}
              format={(v) => formatRate(v, "bps")}
              axisFormat={(v) => formatRateShort(v, "bps")}
            />
            <LineChart
              title={`Packet rate · ${scope === "total" ? "all ports" : `port ${scope}`}`}
              series={SERIES}
              samples={pps}
              windowSec={windowSec}
              now={now}
              format={(v) => formatRate(v, "pps")}
              axisFormat={(v) => formatRateShort(v, "pps")}
            />
          </div>

          <h3 className="sub-head">Per port</h3>
          <div className="table-wrap">
            <table className="num" aria-label="Per-port statistics">
              <thead>
                <tr>
                  <th>Port</th>
                  <th>TX pps</th>
                  <th>RX pps</th>
                  <th>TX L2</th>
                  <th>TX L1</th>
                  <th>RX L2</th>
                  <th>RX L1</th>
                  <th>TX util</th>
                  <th>TX packets</th>
                  <th>RX packets</th>
                  <th>TX bytes</th>
                  <th>RX bytes</th>
                  <th>TX errors</th>
                  <th>RX errors</th>
                </tr>
              </thead>
              <tbody>
                {[...portIds.map((id) => [id, stats.ports[id]] as const), ["Total", stats.total] as const].map(
                  ([id, p]) => (
                    <tr key={id} className={id === "Total" ? "total-row" : undefined}>
                      <td>{id}</td>
                      <td>{formatRate(p.tx_pps, "pps")}</td>
                      <td>{formatRate(p.rx_pps, "pps")}</td>
                      <td>{formatRate(p.tx_bps, "bps")}</td>
                      <td>{formatRate(p.tx_bps_l1, "bps")}</td>
                      <td>{formatRate(p.rx_bps, "bps")}</td>
                      <td>{formatRate(p.rx_bps_l1, "bps")}</td>
                      <td>{id === "Total" ? "—" : `${p.tx_util.toFixed(2)} %`}</td>
                      <td data-testid={`opackets-${id}`}>{formatCount(p.opackets)}</td>
                      <td data-testid={`ipackets-${id}`}>{formatCount(p.ipackets)}</td>
                      <td>{formatCount(p.obytes)}</td>
                      <td>{formatCount(p.ibytes)}</td>
                      <td className={p.oerrors ? "bad-text" : undefined}>{formatCount(p.oerrors)}</td>
                      <td className={p.ierrors ? "bad-text" : undefined}>{formatCount(p.ierrors)}</td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>

          <PgidSection pgids={pgids} />
        </>
      )}
    </section>
  );
}

function PgidSection({ pgids }: { pgids: PgidStats | null }) {
  if (!pgids || (pgids.flow.length === 0 && pgids.latency.length === 0)) {
    return (
      <p className="muted">
        No packet-group (pg_id) statistics: none of the loaded streams use flow or latency
        stats.
      </p>
    );
  }
  return (
    <>
      {pgids.flow.length > 0 && (
        <>
          <h3 className="sub-head">Flow statistics by pg_id</h3>
          <div className="table-wrap">
            <table className="num" aria-label="Flow statistics by pg_id">
              <thead>
                <tr>
                  <th>pg_id</th>
                  <th>TX packets</th>
                  <th>RX packets</th>
                  <th>TX − RX</th>
                  <th>TX pps</th>
                  <th>RX pps</th>
                  <th>TX L1</th>
                  <th>RX L1</th>
                </tr>
              </thead>
              <tbody>
                {pgids.flow.map((f) => (
                  <tr key={f.pg_id} data-testid={`flow-${f.pg_id}`}>
                    <td>{f.pg_id}</td>
                    <td>{formatCount(f.tx_pkts)}</td>
                    <td>{formatCount(f.rx_pkts)}</td>
                    <td>{formatCount(Math.max(0, f.tx_pkts - f.rx_pkts))}</td>
                    <td>{formatRate(f.tx_pps, "pps")}</td>
                    <td>{formatRate(f.rx_pps, "pps")}</td>
                    <td>{formatRate(f.tx_bps_l1, "bps")}</td>
                    <td>{formatRate(f.rx_bps_l1, "bps")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {pgids.latency.length > 0 && (
        <>
          <h3 className="sub-head">Latency by pg_id</h3>
          <div className="table-wrap">
            <table className="num" aria-label="Latency by pg_id">
              <thead>
                <tr>
                  <th>pg_id</th>
                  <th>Min</th>
                  <th>Average</th>
                  <th>Max</th>
                  <th>Max (last 0.5 s)</th>
                  <th>Jitter</th>
                  <th>Dropped</th>
                  <th>Out of order</th>
                  <th>Duplicates</th>
                  <th>Seq too high</th>
                  <th>Seq too low</th>
                </tr>
              </thead>
              <tbody>
                {pgids.latency.map((l) => (
                  <tr key={l.pg_id} data-testid={`latency-${l.pg_id}`}>
                    <td>{l.pg_id}</td>
                    <td>{formatUsec(l.total_min)}</td>
                    <td>{formatUsec(l.average)}</td>
                    <td>{formatUsec(l.total_max)}</td>
                    <td>{formatUsec(l.last_max)}</td>
                    <td>{formatUsec(l.jitter)}</td>
                    <td className={l.dropped ? "bad-text" : undefined}>{formatCount(l.dropped)}</td>
                    <td>{formatCount(l.out_of_order)}</td>
                    <td>{formatCount(l.dup)}</td>
                    <td>{formatCount(l.seq_too_high)}</td>
                    <td>{formatCount(l.seq_too_low)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
