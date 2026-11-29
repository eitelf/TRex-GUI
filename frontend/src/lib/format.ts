function scaled(value: number): [number, string] {
  const abs = Math.abs(value);
  if (abs >= 1e9) return [1e9, "G"];
  if (abs >= 1e6) return [1e6, "M"];
  if (abs >= 1e3) return [1e3, "k"];
  return [1, ""];
}

export function formatRate(value: number, unit: string): string {
  const [div, prefix] = scaled(value);
  return `${(value / div).toFixed(div === 1 ? 0 : 2)} ${prefix}${unit}`;
}

/** Exact counter value with thousands separators (packet/byte counts must be exact). */
export function formatCount(value: number): string {
  return Math.round(value).toLocaleString("en-US");
}

/** Microseconds as µs or ms. */
export function formatUsec(us: number): string {
  if (us >= 1000) return `${(us / 1000).toFixed(2)} ms`;
  return `${us.toFixed(us < 10 ? 1 : 0)} µs`;
}

export function formatSpeed(gbps: number | null): string {
  if (gbps === null) return "—";
  return gbps >= 1 ? `${gbps} Gb/s` : `${gbps * 1000} Mb/s`;
}

export function formatTime(epochSec: number): string {
  const d = new Date(epochSec * 1000);
  const pad = (n: number, w = 2) => String(n).padStart(w, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
}

/** Rate for axis ticks: same scaling, trailing zeros trimmed ("500 kbps", "1.25 Mbps"). */
export function formatRateShort(value: number, unit: string): string {
  const [div, prefix] = scaled(value);
  let n = (value / div).toFixed(div === 1 ? 0 : 2);
  if (n.includes(".")) n = n.replace(/0+$/, "").replace(/\.$/, "");
  return `${n} ${prefix}${unit}`;
}
