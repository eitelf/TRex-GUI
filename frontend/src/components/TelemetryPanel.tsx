// Live telemetry (#9), grouped into labeled cards (#20) so it is clear what each number is
// and where it comes from:
//   Server totals     – sum over all ports (throughput; load & errors)
//   Rates over time   – charts with their own controls; "All ports" = one line per port
//   Per-port counters – exact counters + Clear counters
//   Per-stream (pg_id) – flow and latency statistics, when streams use them
import { useMemo, useState, type ReactNode } from "react";

import type { AstfStats, PgidStats, PortGroup, PortStats, StatsSnapshot } from "../api/types";
import { formatCount, formatRate, formatRateShort, formatUsec } from "../lib/format";
import { groupPortIds, pairsText } from "../lib/portGroups";
import { AstfFlowsCards } from "./AstfFlows";
import { LineChart, type Sample, type Series } from "./LineChart";

/** "all" = one line per port; "total" = sum of all ports; else a port id */
type Scope = "all" | "total" | `${number}`;
type Measure = "bps_l1" | "bps_l2" | "pps";

const WINDOWS = [
  { sec: 60, label: "1 min" },
  { sec: 300, label: "5 min" },
  { sec: 600, label: "10 min" },
];

const MEASURES: { value: Measure; label: string; unit: string }[] = [
  { value: "bps_l1", label: "Bit rate, L1 (on the wire)", unit: "bps" },
  { value: "bps_l2", label: "Bit rate, L2 (frames)", unit: "bps" },
  { value: "pps", label: "Packet rate", unit: "pps" },
];

const TX_RX: Series[] = [
  { key: "tx", label: "TX", color: "var(--series-1)" },
  { key: "rx", label: "RX", color: "var(--series-2)" },
];

/** Categorical palette slots (validated, D-020); colours follow the port, never its rank. */
export const PORT_SLOTS = 8;
export const OTHER_KEY = "other";

/** Series for "all ports": one per port in port order. Past 8 ports the rest fold into
 *  "Other ports" (a 9th colour is never generated). */
export function portSeries(portIds: string[]): Series[] {
  const sorted = [...portIds].sort((a, b) => Number(a) - Number(b));
  const own = sorted.length > PORT_SLOTS ? sorted.slice(0, PORT_SLOTS - 1) : sorted;
  const series: Series[] = own.map((id, i) => ({
    key: `p${id}`,
    label: `Port ${id}`,
    color: `var(--series-${i + 1})`,
  }));
  if (sorted.length > PORT_SLOTS) {
    series.push({
      key: OTHER_KEY,
      label: `Other ports (${sorted.length - own.length})`,
      color: "var(--series-other)",
    });
  }
  return series;
}

export function portColor(portIds: string[], id: string): string {
  return portSeries(portIds).find((s) => s.key === `p${id}`)?.color ?? "var(--series-other)";
}

function value(p: PortStats, dir: "tx" | "rx", m: Measure): number {
  if (m === "pps") return dir === "tx" ? p.tx_pps : p.rx_pps;
  if (m === "bps_l1") return dir === "tx" ? p.tx_bps_l1 : p.rx_bps_l1;
  return dir === "tx" ? p.tx_bps : p.rx_bps;
}

/** One chart (TX vs RX) for the total or a single port. */
export function txRxSamples(
  history: StatsSnapshot[],
  scope: "total" | `${number}`,
  m: Measure,
): Sample[] {
  const out: Sample[] = [];
  for (const s of history) {
    const p = scope === "total" ? s.total : s.ports[scope];
    if (p) out.push({ t: s.timestamp, values: { tx: value(p, "tx", m), rx: value(p, "rx", m) } });
  }
  return out;
}

/** Two charts (TX by port, RX by port) for "all ports". */
export function perPortSamples(history: StatsSnapshot[], series: Series[], m: Measure) {
  const own = new Set(series.filter((s) => s.key !== OTHER_KEY).map((s) => s.key.slice(1)));
  const tx: Sample[] = [];
  const rx: Sample[] = [];
  for (const s of history) {
    const vt: Record<string, number> = {};
    const vr: Record<string, number> = {};
    for (const [id, p] of Object.entries(s.ports)) {
      const key = own.has(id) ? `p${id}` : OTHER_KEY;
      vt[key] = (vt[key] ?? 0) + value(p, "tx", m);
      vr[key] = (vr[key] ?? 0) + value(p, "rx", m);
    }
    tx.push({ t: s.timestamp, values: vt });
    rx.push({ t: s.timestamp, values: vr });
  }
  return { tx, rx };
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

function Card({
  title,
  note,
  actions,
  children,
}: {
  title: string;
  note: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card telemetry-card" aria-label={title}>
      <div className="card-head">
        <div>
          <h3 className="card-title">{title}</h3>
          <p className="card-note">{note}</p>
        </div>
        {actions && <div className="row">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

interface Props {
  stats: StatsSnapshot | null;
  history: StatsSnapshot[];
  pgids: PgidStats | null;
  onClearStats: () => void;
  busy: boolean;
  /** TRex mode of the server (#8): ASTF shows flow counters instead of pg_id statistics */
  mode?: string;
  astf?: AstfStats | null;
  /** #44: show only the ports of this group (after its Start); null = all ports */
  focus?: PortGroup | null;
  onShowAll?: () => void;
}

export function TelemetryPanel({
  stats,
  history,
  pgids,
  onClearStats,
  busy,
  mode,
  astf = null,
  focus = null,
  onShowAll,
}: Props) {
  const [scopeChoice, setScope] = useState<Scope>("all");
  const [measure, setMeasure] = useState<Measure>("bps_l1");
  const [windowSec, setWindowSec] = useState(60);
  const [frozen, setFrozen] = useState<{ history: StatsSnapshot[]; now: number } | null>(null);

  const shown = frozen?.history ?? history;
  // Time axis is anchored to the newest server sample (not the browser clock).
  const now = frozen?.now ?? stats?.timestamp ?? 0;
  const focusKey = focus ? groupPortIds(focus).join(",") : "";
  const portKey = stats
    ? Object.keys(stats.ports)
        .filter((id) => !focusKey || focusKey.split(",").includes(id))
        .join(",")
    : "";
  const portIds = useMemo(
    () => (portKey ? portKey.split(",").sort((a, b) => Number(a) - Number(b)) : []),
    [portKey],
  );
  // a port picked before the group filter came on falls back to "all ports"
  const scope: Scope =
    scopeChoice === "all" || scopeChoice === "total" || portIds.includes(scopeChoice)
      ? scopeChoice
      : "all";
  const series = useMemo(() => portSeries(portIds), [portIds]);
  const m = MEASURES.find((x) => x.value === measure)!;
  const format = (v: number) => formatRate(v, m.unit);
  const axisFormat = (v: number) => formatRateShort(v, m.unit);
  const perPort = useMemo(() => perPortSamples(shown, series, measure), [shown, series, measure]);
  const single = useMemo(
    () => (scope === "all" ? [] : txRxSamples(shown, scope, measure)),
    [shown, scope, measure],
  );
  const g = stats?.global;
  const t = stats?.total;
  const scopeLabel = scope === "total" ? "total of all ports" : `port ${scope}`;
  const windowLabel = WINDOWS.find((w) => w.sec === windowSec)?.label ?? "";

  if (!stats || !g || !t) {
    return (
      <div className="telemetry" role="region" aria-label="Telemetry">
        <section className="card">
          <p className="muted">Waiting for the first statistics sample…</p>
        </section>
      </div>
    );
  }

  return (
    <div className="telemetry" role="region" aria-label="Telemetry">
      {focus && (
        <div className="focus-bar" role="status" aria-label="Port group filter">
          <span>
            Group <strong>{focus.name}</strong> · ports {pairsText(focus)}
          </span>
          {onShowAll && (
            <button type="button" onClick={onShowAll}>
              Show all ports
            </button>
          )}
        </div>
      )}
      <Card title="Server totals" note="Sum over all ports of this TRex server, updated every second.">
        <div className="tile-groups">
          <div className="tile-group" role="group" aria-label="Throughput">
            <h4 className="group-title">Throughput</h4>
            <div className="tiles">
              <Tile
                label="TX rate"
                value={formatRate(t.tx_bps_l1, "bps")}
                sub={`${formatRate(t.tx_pps, "pps")} · L2 ${formatRate(t.tx_bps, "bps")}`}
              />
              <Tile
                label="RX rate"
                value={formatRate(t.rx_bps_l1, "bps")}
                sub={`${formatRate(t.rx_pps, "pps")} · L2 ${formatRate(t.rx_bps, "bps")}`}
              />
            </div>
          </div>
          <div className="tile-group" role="group" aria-label="Load and errors">
            <h4 className="group-title">Load &amp; errors</h4>
            <div className="tiles">
              <Tile
                label="CPU utilization"
                value={`${(g.cpu_util ?? 0).toFixed(1)} %`}
                sub={`RX core ${(g.rx_cpu_util ?? 0).toFixed(1)} %`}
              />
              <Tile
                label="RX drop rate"
                value={formatRate(g.rx_drop_bps ?? 0, "bps")}
                sub={`queue full ${formatCount(g.queue_full ?? 0)}`}
              />
              <Tile
                label="Errors"
                value={formatCount(t.oerrors + t.ierrors)}
                sub={`TX ${formatCount(t.oerrors)} · RX ${formatCount(t.ierrors)}`}
              />
            </div>
          </div>
        </div>
      </Card>

      <Card
        title="Rates over time"
        note={`Last ${windowLabel}, kept in this browser. "All ports" draws one line per port.`}
      >
        <div className="row chart-controls">
          <label className="inline">
            Ports
            <select aria-label="Scope" value={scope} onChange={(e) => setScope(e.target.value as Scope)}>
              <option value="all">All ports (one line each)</option>
              <option value="total">Total of all ports</option>
              {portIds.map((id) => (
                <option key={id} value={id}>
                  Port {id}
                </option>
              ))}
            </select>
          </label>
          <label className="inline">
            Measure
            <select
              aria-label="Measure"
              value={measure}
              onChange={(e) => setMeasure(e.target.value as Measure)}
            >
              {MEASURES.map((x) => (
                <option key={x.value} value={x.value}>
                  {x.label}
                </option>
              ))}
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
            onClick={() => setFrozen(frozen ? null : { history, now: stats.timestamp })}
          >
            {frozen ? "Resume charts" : "Pause charts"}
          </button>
        </div>
        {frozen && (
          <p className="muted" role="status">
            Charts paused at {new Date(frozen.now * 1000).toLocaleTimeString()}; the numbers on
            this page stay live.
          </p>
        )}
        <div className="charts">
          {scope === "all" ? (
            <>
              <LineChart
                title={`Transmitted (TX) by port · ${m.label}`}
                series={series}
                samples={perPort.tx}
                windowSec={windowSec}
                now={now}
                format={format}
                axisFormat={axisFormat}
              />
              <LineChart
                title={`Received (RX) by port · ${m.label}`}
                series={series}
                samples={perPort.rx}
                windowSec={windowSec}
                now={now}
                format={format}
                axisFormat={axisFormat}
              />
            </>
          ) : (
            <LineChart
              title={`TX and RX · ${scopeLabel} · ${m.label}`}
              series={TX_RX}
              samples={single}
              windowSec={windowSec}
              now={now}
              format={format}
              axisFormat={axisFormat}
            />
          )}
        </div>
      </Card>

      <Card
        title="Per-port counters"
        note="Exact counters per port since the last Start or Clear counters; rates are current."
        actions={
          <button type="button" onClick={onClearStats} disabled={busy}>
            Clear counters
          </button>
        }
      >
        {/* rates on top, counts below; at most 3 tables in a row (#37) */}
        {[COUNTER_TABLES.slice(0, 3), COUNTER_TABLES.slice(3)].map((row, i) => (
          <div className="counter-grid" key={i} data-testid={`counter-row-${i}`}>
            {row.map((t) => (
              <CounterTable key={t.title} spec={t} portIds={portIds} stats={stats} />
            ))}
          </div>
        ))}
      </Card>

      {mode === "ASTF" ? (
        <AstfFlowsCards stats={astf} />
      ) : (
        <Card
          title="Per-stream statistics (pg_id)"
          note="Only for streams that carry flow or latency statistics (a packet group id, pg_id)."
        >
          <PgidSection pgids={pgids} />
        </Card>
      )}
    </div>
  );
}

/** Per-port counters split into small tables, TX and RX side by side (#22). */
interface CounterSpec {
  title: string;
  /** columns after "Port": label, value, optional test id prefix */
  cols: {
    label: string;
    get: (p: PortStats, total: boolean) => string;
    testId?: string;
    bad?: (p: PortStats) => boolean;
  }[];
}

const COUNTER_TABLES: CounterSpec[] = [
  {
    title: "Packet rate",
    cols: [
      { label: "TX", get: (p) => formatRate(p.tx_pps, "pps") },
      { label: "RX", get: (p) => formatRate(p.rx_pps, "pps") },
    ],
  },
  {
    title: "Bit rate L1 (on the wire)",
    cols: [
      { label: "TX", get: (p) => formatRate(p.tx_bps_l1, "bps") },
      { label: "RX", get: (p) => formatRate(p.rx_bps_l1, "bps") },
      { label: "TX util", get: (p, total) => (total ? "—" : `${p.tx_util.toFixed(2)} %`) },
    ],
  },
  {
    title: "Bit rate L2 (frames)",
    cols: [
      { label: "TX", get: (p) => formatRate(p.tx_bps, "bps") },
      { label: "RX", get: (p) => formatRate(p.rx_bps, "bps") },
    ],
  },
  {
    title: "Packets",
    cols: [
      { label: "TX", get: (p) => formatCount(p.opackets), testId: "opackets" },
      { label: "RX", get: (p) => formatCount(p.ipackets), testId: "ipackets" },
    ],
  },
  {
    title: "Bytes",
    cols: [
      { label: "TX", get: (p) => formatCount(p.obytes), testId: "obytes" },
      { label: "RX", get: (p) => formatCount(p.ibytes), testId: "ibytes" },
    ],
  },
  {
    title: "Error counters",
    cols: [
      { label: "TX", get: (p) => formatCount(p.oerrors), bad: (p) => p.oerrors > 0 },
      { label: "RX", get: (p) => formatCount(p.ierrors), bad: (p) => p.ierrors > 0 },
    ],
  },
];

function CounterTable({
  spec,
  portIds,
  stats,
}: {
  spec: CounterSpec;
  portIds: string[];
  stats: StatsSnapshot;
}) {
  const rows = [
    ...portIds.map((id) => [id, stats.ports[id]] as const),
    ["Total", stats.total] as const,
  ].filter((r): r is readonly [string, PortStats] => r[1] !== undefined);
  return (
    <div className="table-wrap counter-table">
      <table className="num" aria-label={spec.title}>
        <caption>{spec.title}</caption>
        <thead>
          <tr>
            <th>Port</th>
            {spec.cols.map((c) => (
              <th key={c.label}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([id, p]) => (
            <tr key={id} className={id === "Total" ? "total-row" : undefined}>
              <td>
                {id !== "Total" && (
                  <span
                    className="swatch"
                    style={{ background: portColor(portIds, id) }}
                    aria-hidden="true"
                  />
                )}{" "}
                {id}
              </td>
              {spec.cols.map((c) => (
                <td
                  key={c.label}
                  data-testid={c.testId ? `${c.testId}-${id}` : undefined}
                  className={c.bad?.(p) ? "bad-text" : undefined}
                >
                  {c.get(p, id === "Total")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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
          <h4 className="group-title">Flow statistics by pg_id</h4>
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
          <h4 className="group-title">Latency by pg_id</h4>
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
