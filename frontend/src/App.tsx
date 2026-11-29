import { useCallback, useEffect, useState } from "react";

import { api } from "./api/client";
import { useLive } from "./api/live";
import type { ConnectionConfig, PortInfo, ProfileRequest, ServerInfo } from "./api/types";
import { ConnectionPanel } from "./components/ConnectionPanel";
import { ErrorBanner } from "./components/ErrorBanner";
import { PortsPanel } from "./components/PortsPanel";
import { TrafficPanel } from "./components/TrafficPanel";
import { explainError, type Explained } from "./lib/errors";
import { applyTheme, loadThemeChoice, saveThemeChoice, type ThemeChoice } from "./theme";

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export default function App() {
  const [theme, setTheme] = useState<ThemeChoice>(loadThemeChoice);
  const [server, setServer] = useState<ServerInfo | null>(null);
  const [config, setConfig] = useState<ConnectionConfig | null>(null);
  const [rest, setRest] = useState<{ ports: PortInfo[]; at: number }>({ ports: [], at: 0 });
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const connected = server !== null;
  const live = useLive(connected);

  useEffect(() => {
    applyTheme(theme);
    saveThemeChoice(theme);
  }, [theme]);

  // Whichever port list is newer wins: REST (after a command) or the live WebSocket push
  // (issue #6: "state updates live").
  const ports = live.ports && live.portsAt >= rest.at ? live.ports : rest.ports;

  const refreshPorts = useCallback(async () => {
    const list = await api.ports();
    setRest({ ports: list, at: Date.now() });
    return list;
  }, []);

  const onConnected = useCallback(
    (s: ServerInfo, c: ConnectionConfig | null) => {
      setServer(s);
      setConfig(c);
      refreshPorts()
        .then((list) => setSelected(new Set(list.map((p) => p.port_id))))
        .catch((e) => setError(explainError(e)));
    },
    [refreshPorts],
  );

  // Restore an existing bridge session (e.g. after a page reload).
  useEffect(() => {
    api
      .session()
      .then((s) => {
        if (s.connected && s.server) onConnected(s.server, s.config);
      })
      .catch(() => undefined);
  }, [onConnected]);

  /** Run a command, then refresh ports. Returns true on success. */
  const run = useCallback(
    async (fn: () => Promise<unknown>): Promise<boolean> => {
      setBusy(true);
      setError(null);
      try {
        await fn();
        return true;
      } catch (e) {
        setError(explainError(e));
        return false;
      } finally {
        await refreshPorts().catch(() => undefined);
        setBusy(false);
      }
    },
    [refreshPorts],
  );

  const onDisconnected = () => {
    setServer(null);
    setConfig(null);
    setRest({ ports: [], at: Date.now() });
    setSelected(new Set());
  };

  const selectedPorts = ports.filter((p) => selected.has(p.port_id));

  return (
    <div className="app">
      <header className="topbar">
        <h1>TRex GUI</h1>
        <span className="badge">Stateless</span>
        <span className={`pill ${connected ? (live.online ? "ok" : "warn") : ""}`}>
          {connected
            ? `${server.host} · ${server.version}${live.online ? "" : " · live updates offline"}`
            : "Not connected"}
        </span>
        <label className="theme-picker">
          Theme
          <select
            aria-label="Theme"
            value={theme}
            onChange={(e) => setTheme(e.target.value as ThemeChoice)}
          >
            {THEMES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </header>
      <main className="content">
        <ConnectionPanel
          server={server}
          config={config}
          onConnected={onConnected}
          onDisconnected={onDisconnected}
        />
        {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
        {connected && (
          <>
            <PortsPanel
              ports={ports}
              selected={selected}
              onSelect={setSelected}
              busy={busy}
              onAcquire={(ids, force) => run(() => api.acquire(ids, force))}
              onRelease={(ids) => run(() => api.release(ids))}
              onServiceMode={(ids, on) => run(() => api.serviceMode(ids, on))}
            />
            <TrafficPanel
              selectedPorts={selectedPorts}
              busy={busy}
              onLoadProfile={(req: ProfileRequest) => run(() => api.loadProfile(req))}
              onRemoveStreams={(ids) => run(() => api.removeStreams(ids))}
              onStart={(req) => run(() => api.start(req))}
              onStop={(ids) => run(() => api.stop(ids))}
              onPause={(ids) => run(() => api.pause(ids))}
              onResume={(ids) => run(() => api.resume(ids))}
              onUpdate={(ids, mult) => run(() => api.update(ids, mult))}
            />
          </>
        )}
      </main>
    </div>
  );
}
