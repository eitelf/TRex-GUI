// Small dependency-free SVG time-series chart (D-014).
// One y-axis (never dual), thin 2px lines with a surface halo, legend + direct end labels,
// recessive grid, crosshair that snaps to the nearest sample with a tooltip listing every
// series, and keyboard access (focus, then arrow keys).
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

export interface Series {
  key: string;
  label: string;
  color: string; // CSS color, normally a var(--series-n)
}

export interface Sample {
  t: number; // seconds (epoch)
  values: Record<string, number>;
}

interface Props {
  title: string;
  series: Series[];
  samples: Sample[];
  windowSec: number;
  now: number;
  format: (v: number) => string;
  axisFormat?: (v: number) => string;
  height?: number;
}

const M = { top: 12, right: 64, bottom: 24, left: 72 };
// dataviz rule: direct end labels for up to 4 lines; above that the legend + tooltip carry it
export const MAX_DIRECT_LABELS = 4;

export function niceMax(v: number): number {
  if (!(v > 0)) return 1;
  const exp = 10 ** Math.floor(Math.log10(v));
  const f = v / exp;
  const step = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
  return step * exp;
}

function useWidth(ref: React.RefObject<HTMLDivElement | null>): number {
  const [w, setW] = useState(640);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(280, Math.floor(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return w;
}

export function LineChart({
  title,
  series,
  samples,
  windowSec,
  now,
  format,
  axisFormat = format,
  height = 200,
}: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const width = useWidth(wrap);
  const [hover, setHover] = useState<number | null>(null);

  const t0 = now - windowSec;
  const visible = useMemo(() => samples.filter((s) => s.t >= t0 && s.t <= now), [samples, t0, now]);
  const plotW = width - M.left - M.right;
  const plotH = height - M.top - M.bottom;
  const yMax = niceMax(
    Math.max(0, ...visible.flatMap((s) => series.map((se) => s.values[se.key] ?? 0))),
  );
  const x = (t: number) => M.left + ((t - t0) / windowSec) * plotW;
  const y = (v: number) => M.top + plotH - (v / yMax) * plotH;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * yMax);

  const paths = series.map((se) => ({
    ...se,
    d: visible
      .map((s, i) => `${i ? "L" : "M"}${x(s.t).toFixed(1)},${y(s.values[se.key] ?? 0).toFixed(1)}`)
      .join(""),
  }));

  // Direct labels at the line ends, nudged apart when lines overlap (TX == RX on loopback).
  const last = visible.at(-1);
  const labels = series
    .map((se) => ({ ...se, ly: last ? y(last.values[se.key] ?? 0) : 0 }))
    .sort((a, b) => a.ly - b.ly);
  for (let i = 1; i < labels.length; i++) {
    if (labels[i].ly - labels[i - 1].ly < 14) labels[i].ly = labels[i - 1].ly + 14;
  }

  const h = hover !== null && visible[hover] ? visible[hover] : null;

  function onMove(e: PointerEvent<SVGRectElement>) {
    if (!visible.length) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const t = t0 + ((e.clientX - rect.left) / rect.width) * windowSec;
    let best = 0;
    for (let i = 1; i < visible.length; i++) {
      if (Math.abs(visible[i].t - t) < Math.abs(visible[best].t - t)) best = i;
    }
    setHover(best);
  }

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    if (!visible.length) return;
    const cur = hover ?? visible.length - 1;
    if (e.key === "ArrowLeft") setHover(Math.max(0, cur - 1));
    else if (e.key === "ArrowRight") setHover(Math.min(visible.length - 1, cur + 1));
    else if (e.key === "Escape") setHover(null);
    else return;
    e.preventDefault();
  }

  const summary = last
    ? series.map((se) => `${se.label} ${format(last.values[se.key] ?? 0)}`).join(", ")
    : "no data yet";

  return (
    <figure className="chart">
      <figcaption className="chart-head">
        <span className="chart-title">{title}</span>
        {series.length > 1 && (
          <span className="legend">
            {series.map((se) => (
              <span key={se.key} className="legend-item">
                <span className="swatch" style={{ background: se.color }} />
                {se.label}
              </span>
            ))}
          </span>
        )}
      </figcaption>
      <div
        ref={wrap}
        className="chart-body"
        tabIndex={0}
        onKeyDown={onKey}
        onFocus={() => visible.length && setHover((v) => v ?? visible.length - 1)}
        onBlur={() => setHover(null)}
        role="img"
        aria-label={`${title}: ${summary}`}
      >
        <svg width={width} height={height} aria-hidden="true">
          {ticks.map((v) => (
            <g key={v}>
              <line className="grid" x1={M.left} x2={M.left + plotW} y1={y(v)} y2={y(v)} />
              <text className="axis" x={M.left - 8} y={y(v)} dy="0.32em" textAnchor="end">
                {axisFormat(v)}
              </text>
            </g>
          ))}
          {[windowSec, windowSec / 2, 0].map((ago) => (
            <text
              key={ago}
              className="axis"
              x={x(now - ago)}
              y={height - 6}
              textAnchor={ago === windowSec ? "start" : ago === 0 ? "end" : "middle"}
            >
              {ago === 0 ? "now" : `−${ago >= 60 ? `${ago / 60} min` : `${ago} s`}`}
            </text>
          ))}
          {paths.map((p) => (
            <path key={`halo-${p.key}`} d={p.d} className="halo" />
          ))}
          {paths.map((p) => (
            <path key={p.key} d={p.d} className="line" style={{ stroke: p.color }} />
          ))}
          {last &&
            series.length <= MAX_DIRECT_LABELS &&
            labels.map((l) => (
              <text key={l.key} className="end-label" x={M.left + plotW + 8} y={l.ly} dy="0.32em">
                {l.label}
              </text>
            ))}
          {h && (
            <g>
              <line className="crosshair" x1={x(h.t)} x2={x(h.t)} y1={M.top} y2={M.top + plotH} />
              {series.map((se) => (
                <circle
                  key={se.key}
                  className="marker"
                  cx={x(h.t)}
                  cy={y(h.values[se.key] ?? 0)}
                  r={4}
                  style={{ fill: se.color }}
                />
              ))}
            </g>
          )}
          <rect
            className="hit"
            x={M.left}
            y={M.top}
            width={Math.max(0, plotW)}
            height={Math.max(0, plotH)}
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
          />
        </svg>
        {h && (
          <div
            className="tooltip"
            role="status"
            style={{
              left: Math.min(x(h.t) + 12, width - 170),
              top: M.top,
            }}
          >
            <div className="tooltip-time">{new Date(h.t * 1000).toLocaleTimeString()}</div>
            {series.map((se) => (
              <div key={se.key} className="tooltip-row">
                <span className="swatch" style={{ background: se.color }} />
                <span>{se.label}</span>
                <strong>{format(h.values[se.key] ?? 0)}</strong>
              </div>
            ))}
          </div>
        )}
      </div>
    </figure>
  );
}
