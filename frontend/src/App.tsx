import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, api } from "./api/client";
import { useLive } from "./api/live";
import type {
  ConnectionConfig,
  ErrorCode,
  PortInfo,
  ProfileRequest,
  ServerInfo,
  TrexEvent,
} from "./api/types";
import { ConnectionPanel } from "./components/ConnectionPanel";
import { ErrorBanner } from "./components/ErrorBanner";
import { EventLog } from "./components/EventLog";
import { PortsPanel } from "./components/PortsPanel";
import {
  planStop,
  StopAllButton,
  StopTakeoverDialog,
  type StopPlan,
} from "./components/StopControl";
import { TelemetryPanel } from "./components/TelemetryPanel";
import { TrafficPanel } from "./components/TrafficPanel";
import { explainError, type Explained } from "./lib/errors";
import { mergeEvents } from "./lib/events";
import { hrefFor, PAGES, useRoute } from "./lib/router";
import { applyTheme, loadThemeChoice, saveThemeChoice, type ThemeChoice } from "./theme";

const UI_ONLY_CODES = new Set<ErrorCode>(["network_error", "validation_error", "unauthorized"]);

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

  // --- event log (#10) -----------------------------------------------------------------
  const [eventHistory, setEventHistory] = useState<TrexEvent[]>([]);
  const [localEvents, setLocalEvents] = useState<TrexEvent[]>([]);
  const [clearedSeq, setClearedSeq] = useState(0);
  const localSeq = useRef(0);
  const events = useMemo(
    () => mergeEvents(eventHistory, live.events, localEvents, clearedSeq),
    [eventHistory, live.events, localEvents, clearedSeq],
  );
  const loadEventHistory = useCallback(() => {
    api
      .events()
      .then((list) => setEventHistory(Array.isArray(list) ? list : []))
      .catch(() => undefined);
  }, []);
  const logLocal = useCallback((err: unknown) => {
    // Errors the bridge records itself arrive via history/WebSocket; log only the rest.
    if (err instanceof ApiError && !UI_ONLY_CODES.has(err.code)) return;
    const message = err instanceof Error ? err.message : String(err);
    localSeq.current -= 1;
    const ev: TrexEvent = {
      timestamp: Date.now() / 1000,
      severity: "error",
      source: "ui",
      message,
      seq: localSeq.current,
    };
    setLocalEvents((l) => [...l, ev]);
  }, []);
  const clearEvents = useCallback(() => {
    setClearedSeq(Math.max(clearedSeq, ...events.map((e) => e.seq)));
    setLocalEvents([]);
    api.clearEvents().catch(() => undefined);
  }, [clearedSeq, events]);

  const refreshPorts = useCallback(async () => {
    const list = await api.ports();
    setRest({ ports: list, at: Date.now() });
    return list;
  }, []);

  const onConnected = useCallback(
    (s: ServerInfo, c: ConnectionConfig | null) => {
      setServer(s);
      setConfig(c);
      loadEventHistory();
      refreshPorts()
        .then((list) => setSelected(new Set(list.map((p) => p.port_id))))
        .catch((e) => setError(explainError(e)));
    },
    [refreshPorts, loadEventHistory],
  );

  // Restore an existing bridge session (e.g. after a page reload).
  useEffect(() => {
    api
      .session()
      .then((s) => {
        if (s.connected && s.server) onConnected(s.server, s.config);
        else loadEventHistory();
      })
      .catch(() => undefined);
  }, [onConnected, loadEventHistory]);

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
        logLocal(e);
        return false;
      } finally {
        await refreshPorts().catch(() => undefined);
        setBusy(false);
      }
    },
    [refreshPorts, logLocal],
  );

  const onDisconnected = () => {
    setServer(null);
    setConfig(null);
    setRest({ ports: [], at: Date.now() });
    setSelected(new Set());
  };

  const selectedPorts = ports.filter((p) => selected.has(p.port_id));

  // --- stop any running traffic, whoever started it (#16) --------------------------------
  const [stopConfirm, setStopConfirm] = useState<StopPlan | null>(null);
  const requestStop = useCallback(
    (plan: StopPlan | null) => {
      if (!plan) return;
      if (plan.foreign.length > 0) setStopConfirm(plan);
      else void run(() => api.stop(plan.ports));
    },
    [run],
  );

  // --- pages (#17) ------------------------------------------------------------------------
  const page = useRoute();
  const mainRef = useRef<HTMLElement>(null);
  const firstRender = useRef(true);
  useEffect(() => {
    const label = PAGES.find((p) => p.id === page)?.label ?? "";
    document.title = `${label} · TRex GUI`;
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    mainRef.current?.focus(); // announce the new page to keyboard/screen-reader users
  }, [page]);
  const errorCount = events.filter((e) => e.severity === "error").length;

  const needsConnection = (
    <section className="card" aria-label="Not connected">
      <p>
        Not connected to a TRex server. <a href={hrefFor("server")}>Connect on the Server page</a>.
      </p>
    </section>
  );

  return (
    <div className="app">
      <header className="topbar">
        <h1>TRex GUI</h1>
        <span className="badge">Stateless</span>
        <nav aria-label="Main" className="tabs">
          {PAGES.map((p) => (
            <a
              key={p.id}
              href={hrefFor(p.id)}
              aria-current={page === p.id ? "page" : undefined}
              className="tab"
            >
              {p.label}
              {p.id === "logs" && errorCount > 0 && (
                <span className="count" aria-label={`${errorCount} errors`}>
                  {errorCount}
                </span>
              )}
            </a>
          ))}
        </nav>
        <span className={`pill ${connected ? (live.online ? "ok" : "warn") : ""}`}>
          {connected
            ? `${server.host} · ${server.version}${live.online ? "" : " · live updates offline"}`
            : "Not connected"}
        </span>
        {connected && (
          <StopAllButton ports={ports} busy={busy} onStop={(plan) => requestStop(plan)} />
        )}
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
      <main className="content" ref={mainRef} tabIndex={-1} aria-label={`${page} page`}>
        {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
        {page === "server" && (
          <ConnectionPanel
            server={server}
            config={config}
            onConnected={onConnected}
            onDisconnected={onDisconnected}
            onFailed={(e) => {
              logLocal(e);
              loadEventHistory(); // the bridge recorded the failed attempt
            }}
          />
        )}
        {page === "server" && connected && (
          <p className="muted">
            Next: acquire ports and start traffic on the{" "}
            <a href={hrefFor("traffic")}>Traffic page</a>.
          </p>
        )}
        {page === "traffic" && !connected && needsConnection}
        {page === "traffic" && connected && (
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
              onStop={(ids) => requestStop(planStop(ports.filter((p) => ids.includes(p.port_id))))}
              onPause={(ids) => run(() => api.pause(ids))}
              onResume={(ids) => run(() => api.resume(ids))}
              onUpdate={(ids, mult) => run(() => api.update(ids, mult))}
            />
          </>
        )}
        {page === "telemetry" && !connected && needsConnection}
        {page === "telemetry" && connected && (
          <TelemetryPanel
            stats={live.stats}
            history={live.history}
            pgids={live.pgids}
            busy={busy}
            onClearStats={() => run(() => api.clearStats())}
          />
        )}
        {page === "logs" && <EventLog events={events} onClear={clearEvents} />}
      </main>
      {stopConfirm && (
        <StopTakeoverDialog
          plan={stopConfirm}
          onCancel={() => setStopConfirm(null)}
          onConfirm={() => {
            const ids = stopConfirm.ports;
            setStopConfirm(null);
            void run(() => api.stop(ids, true));
          }}
        />
      )}
    </div>
  );
}
