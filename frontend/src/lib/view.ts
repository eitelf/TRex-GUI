// Which connected servers the pages show (#18): one by default (the "primary" server), or
// several when the user switches to the multi-server view. A per-browser preference
// (localStorage); the server database itself lives on the bridge (D-019).

export interface ViewPrefs {
  primary: string | null;
  multi: boolean;
  shown: string[];
}

const KEY = "trex-gui.view";
export const DEFAULT_VIEW: ViewPrefs = { primary: null, multi: false, shown: [] };

export function loadView(): ViewPrefs {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY) ?? "null") as Partial<ViewPrefs> | null;
    if (v && typeof v === "object") {
      return {
        primary: typeof v.primary === "string" ? v.primary : null,
        multi: v.multi === true,
        shown: Array.isArray(v.shown) ? v.shown.filter((x) => typeof x === "string") : [],
      };
    }
  } catch {
    /* storage unavailable or corrupt */
  }
  return DEFAULT_VIEW;
}

export function saveView(v: ViewPrefs): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(v));
  } catch {
    /* storage unavailable */
  }
}

/** The connected server ids to show, in server-list order. */
export function resolveView(prefs: ViewPrefs, connectedIds: string[]): string[] {
  if (connectedIds.length === 0) return [];
  const primary =
    prefs.primary && connectedIds.includes(prefs.primary) ? prefs.primary : connectedIds[0];
  if (prefs.multi) {
    const shown = connectedIds.filter((id) => prefs.shown.includes(id));
    return shown.length > 0 ? shown : [primary];
  }
  return [primary];
}
