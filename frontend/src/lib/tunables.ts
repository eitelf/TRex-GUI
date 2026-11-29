// Parse profile tunables from "key=value" lines (or comma separated) into an object.
// The bridge forwards them to STLClient.add_profile(**tunables), which TRex v3 turns into
// argparse "--key value" arguments.

export type Tunables = Record<string, string | number | boolean>;

export class TunablesError extends Error {}

function coerce(v: string): string | number | boolean {
  if (v === "true") return true;
  if (v === "false") return false;
  if (v !== "" && !Number.isNaN(Number(v))) return Number(v);
  return v;
}

export function parseTunables(text: string): Tunables {
  const out: Tunables = {};
  for (const raw of text.split(/[\n,]/)) {
    const item = raw.trim();
    if (!item || item.startsWith("#")) continue;
    const eq = item.indexOf("=");
    if (eq <= 0) throw new TunablesError(`expected key=value, got "${item}"`);
    const key = item.slice(0, eq).trim().replace(/^--/, "");
    if (!/^[A-Za-z_][\w-]*$/.test(key)) throw new TunablesError(`invalid tunable name "${key}"`);
    out[key] = coerce(item.slice(eq + 1).trim());
  }
  return out;
}
