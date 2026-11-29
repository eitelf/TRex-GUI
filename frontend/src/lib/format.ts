export function formatRate(value: number, unit: string): string {
  const abs = Math.abs(value);
  const [div, prefix] =
    abs >= 1e9 ? [1e9, "G"] : abs >= 1e6 ? [1e6, "M"] : abs >= 1e3 ? [1e3, "k"] : [1, ""];
  return `${(value / div).toFixed(div === 1 ? 0 : 2)} ${prefix}${unit}`;
}

export function formatSpeed(gbps: number | null): string {
  if (gbps === null) return "—";
  return gbps >= 1 ? `${gbps} Gb/s` : `${gbps * 1000} Mb/s`;
}
