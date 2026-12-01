// Port groups (#21, #23): src[i] is paired with dst[i] (by order). Sources send the profile's
// forward direction; destinations receive, and send the reverse direction when bidirectional.
import type { PortGroup, ServerState } from "../api/types";

export type Role = "source" | "destination";

/** (source, destination) pairs of a group, in order. */
export function pairs(g: PortGroup): [number, number][] {
  return g.src.map((s, i) => [s, g.dst[i]]);
}

/** Every port of a group: sources first, then destinations. */
export function groupPortIds(g: PortGroup): number[] {
  return [...g.src, ...g.dst];
}

/** Ports that send: the sources, plus the destinations when bidirectional. */
export function txPorts(g: PortGroup): number[] {
  return g.bidirectional ? groupPortIds(g) : [...g.src];
}

/** Profile direction per port: sources forward (0), destinations reverse (1) (D-021). */
export function groupDirections(g: PortGroup): Record<number, number> {
  const out: Record<number, number> = {};
  for (const p of g.src) out[p] = 0;
  for (const p of g.dst) out[p] = 1;
  return out;
}

/** "0 → 1, 2 → 3" */
export function pairsText(g: PortGroup): string {
  return pairs(g)
    .map(([s, d]) => `${s} → ${d}`)
    .join(", ");
}

/** Which group a port belongs to, its role there and its partner port. */
export function roleOf(
  groups: PortGroup[],
  port: number,
): { group: PortGroup; role: Role; partner: number } | null {
  for (const g of groups) {
    const i = g.src.indexOf(port);
    if (i >= 0) return { group: g, role: "source", partner: g.dst[i] };
    const j = g.dst.indexOf(port);
    if (j >= 0) return { group: g, role: "destination", partner: g.src[j] };
  }
  return null;
}

/** Ports in no group: TRex cannot run a test on them alone. */
export function ungroupedPorts(portIds: number[], groups: PortGroup[]): number[] {
  const used = new Set(groups.flatMap(groupPortIds));
  return portIds.filter((id) => !used.has(id));
}

/** Client-side check, same rules as the bridge (which has the final say). */
export function groupProblems(groups: PortGroup[], portIds: number[]): string[] {
  const out: string[] = [];
  const names = new Set<string>();
  const used = new Map<number, string>();
  for (const g of groups) {
    const label = g.name.trim() || "(unnamed)";
    if (!g.name.trim()) out.push("Every group needs a name.");
    else if (names.has(g.name.trim().toLowerCase())) out.push(`Duplicate group name "${label}".`);
    names.add(g.name.trim().toLowerCase());
    if (g.src.length === 0 || g.dst.length === 0)
      out.push(`"${label}": needs at least one source and one destination port.`);
    if (g.src.length !== g.dst.length)
      out.push(`"${label}": needs as many destination ports as source ports.`);
    for (const [s, d] of pairs(g))
      if (s === d) out.push(`"${label}": source and destination must be different ports.`);
    const seen = new Set<number>();
    for (const p of groupPortIds(g)) {
      if (!portIds.includes(p)) out.push(`"${label}": port ${p} does not exist.`);
      else if (seen.has(p)) out.push(`"${label}": port ${p} is used twice in the group.`);
      else if (used.has(p) && used.get(p) !== label)
        out.push(
          `Port ${p} is in "${used.get(p)}" and "${label}"; a port can be in one group only.`,
        );
      seen.add(p);
      used.set(p, label);
    }
  }
  return [...new Set(out)];
}

/** Manual port names of a server (#25). */
export function portNames(s: Pick<ServerState, "port_settings">): Record<number, string> {
  const out: Record<number, string> = {};
  for (const [k, v] of Object.entries(s.port_settings ?? {})) if (v.name) out[Number(k)] = v.name;
  return out;
}

/** "Port 0 (to DUT eth1)" or "Port 0" */
export function portLabel(id: number, names?: Record<number, string>): string {
  const n = names?.[id];
  return n ? `Port ${id} (${n})` : `Port ${id}`;
}
