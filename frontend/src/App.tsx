import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiError, api } from "./api/client";
import { EMPTY_SERVER_LIVE, useLive } from "./api/live";
import type { ErrorCode, PortInfo, ProfileRequest, ServerState, TrexEvent } from "./api/types";
import { ErrorBanner } from "./components/ErrorBanner";
import { EventLog, inView } from "./components/EventLog";
import { AstfTrafficPanel } from "./components/AstfTrafficPanel";
import { PortGroupsEditor } from "./components/PortGroupsEditor";
import { portNames } from "./lib/portGroups";
import { PortsPanel } from "./components/PortsPanel";
import { RecordControl } from "./components/RecordControl";
import { ReportsPage } from "./components/ReportsPage";
import { HostNetworkCard } from "./components/HostNetworkCard";
import { ServerDatabase } from "./components/ServerDatabase";
import { TimeRefCard } from "./components/TimeRefCard";
import { useTimeRef } from "./lib/timeRef";
import {
  planStop,
  planStopAll,
  StopAllButton,
  StopTakeoverDialog,
  type StopTarget,
} from "./components/StopControl";
import { TelemetryPanel } from "./components/TelemetryPanel";
import { TrafficPanel } from "./components/TrafficPanel";
import { ViewSelector } from "./components/ViewSelector";
import { explainError, type Explained } from "./lib/errors";
import { mergeEvents } from "./lib/events";
import { getOpenTelemetry } from "./lib/prefs";
import { hrefFor, navigate, PAGES, useRoute, useRouteParams } from "./lib/router";
import { loadView, resolveView, saveView, type ViewPrefs } from "./lib/view";
import { applyTheme, loadThemeChoice, saveThemeChoice, type ThemeChoice } from "./theme";

const UI_ONLY_CODES = new Set<ErrorCode>(["network_error", "validation_error", "unauthorized"]);

/** The Swagger UI of the bridge (FastAPI docs_url, service/api.py). */
const API_DOCS_URL = "/api/docs";

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

/** "STL" -> "Stateless (STL)", "ASTF" -> "Advanced Stateful (ASTF)" (#8) */
function modeName(mode: string | undefined): string {
  if (mode === "ASTF") return "Advanced Stateful (ASTF)";
  if (mode === "STL") return "Stateless (STL)";
  return mode ?? "";
}

function ServerSection({
  server,
  multi,
  children,
  onChanged,
}: {
  server: ServerState;
  multi: boolean;
  children: ReactNode;
  /** given: show the Record test control (#31) */
  onChanged?: () => void;
}) {
  return (
    <section
      className={`server-section${multi ? " multi" : ""}`}
      aria-label={`Server ${server.name}`}
      data-server-id={server.id}
    >
      <h2 className="server-title">
        {server.name}
        <span className="muted">
          {server.host}:{server.sync_port} · {server.info?.version} ·{" "}
          <span data-testid={`mode-${server.name}`}>{modeName(server.info?.mode)}</span>
        </span>
      </h2>
      {onChanged && <RecordControl server={server} onChanged={onChanged} />}
      {children}
    </section>
  );
}

export default function App() {
  const [theme, setTheme] = useState<ThemeChoice>(loadThemeChoice);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const [timeRef, reloadTimeRef] = useTimeRef(); // NTP/PTP reference (#39)
  const live = useLive();

  useEffect(() => {
    applyTheme(theme);
    saveThemeChoice(theme);
  }, [theme]);

  // --- server database (#18): REST snapshot or live push, whichever is newer ----------------
  const [restServers, setRestServers] = useState<{ list: ServerState[]; at: number }>({
    list: [],
    at: 0,
  });
  const servers = live.servers && live.serversAt >= restServers.at ? live.servers : restServers.list;
  const refreshServers = useCallback(() => {
    api
      .servers()
      .then((list) => setRestServers({ list, at: Date.now() }))
      .catch(() => undefined);
  }, []);
  const connected = useMemo(() => servers.filter((s) => s.connected), [servers]);
  const serverNames = useMemo(
    () => Object.fromEntries(servers.map((s) => [s.id, s.name])),
    [servers],
  );

  // --- which servers the pages show: one by default, several on request (#18) -------------
  const [viewPrefs, setViewPrefs] = useState<ViewPrefs>(loadView);
  const updateView = useCallback((p: ViewPrefs) => {
    setViewPrefs(p);
    saveView(p);
  }, []);
  const shownIds = resolveView(
    viewPrefs,
    connected.map((s) => s.id),
  );
  const shown = shownIds.map((id) => connected.find((s) => s.id === id)!);
  const multi = viewPrefs.multi && shown.length > 1;
  // TRex modes of the servers shown (#8): the header badge
  const headerModes = [...new Set(shown.map((s) => s.info?.mode).filter(Boolean))].map((m) =>
    m === "ASTF" ? "ASTF" : "Stateless",
  );

  // --- ports per server: REST (after commands) or live push, whichever is newer -----------
  const [restPorts, setRestPorts] = useState<Record<string, { ports: PortInfo[]; at: number }>>(
    {},
  );
  const portsOf = useCallback(
    (id: string): PortInfo[] => {
      const l = live.byServer[id];
      const r = restPorts[id];
      if (l?.ports && l.portsAt >= (r?.at ?? 0)) return l.ports;
      return r?.ports ?? [];
    },
    [live.byServer, restPorts],
  );
  const refreshPorts = useCallback(async (id: string) => {
    const list = await api.server(id).ports();
    setRestPorts((r) => ({ ...r, [id]: { ports: list, at: Date.now() } }));
  }, []);
  const shownKey = shownIds.join(",");
  useEffect(() => {
    for (const id of shownKey.split(",").filter(Boolean)) {
      api
        .server(id)
        .ports()
        .then((list) => setRestPorts((r) => ({ ...r, [id]: { ports: list, at: Date.now() } })))
        .catch(() => undefined);
    }
  }, [shownKey]);

  // port selection per server (default: all ports)
  const [selection, setSelection] = useState<Record<string, Set<number>>>({});
  const selectedOf = (id: string) =>
    selection[id] ?? new Set(portsOf(id).map((p) => p.port_id));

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
      server: null,
    };
    setLocalEvents((l) => [...l, ev]);
  }, []);
  const clearEvents = useCallback(() => {
    setClearedSeq(Math.max(clearedSeq, ...events.map((e) => e.seq)));
    setLocalEvents([]);
    api.clearEvents().catch(() => undefined);
  }, [clearedSeq, events]);

  // initial load: server list and event history (the WebSocket keeps them current)
  useEffect(() => {
    api
      .servers()
      .then((list) => setRestServers({ list, at: Date.now() }))
      .catch(() => undefined);
    loadEventHistory();
  }, [loadEventHistory]);

  /** Run a command, then refresh the ports of the given servers. Returns true on success. */
  const run = useCallback(
    async (serverIds: string[], fn: () => Promise<unknown>): Promise<boolean> => {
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
        await Promise.all(serverIds.map((id) => refreshPorts(id).catch(() => undefined)));
        setBusy(false);
      }
    },
    [refreshPorts, logLocal],
  );

  // --- stop running traffic on the servers shown, whoever started it (#16, #18) ----------
  const [stopConfirm, setStopConfirm] = useState<StopTarget[] | null>(null);
  const doStop = (targets: StopTarget[], force: boolean) =>
    run(
      targets.map((t) => t.server.id),
      () =>
        Promise.all(
          targets.map((t) => api.server(t.server.id).stop(t.ports, force && t.foreign.length > 0)),
        ),
    );
  const requestStop = (targets: StopTarget[]) => {
    if (targets.length === 0) return;
    if (targets.some((t) => t.foreign.length > 0)) setStopConfirm(targets);
    else void doStop(targets, false);
  };
  const stopTargets = planStopAll(shown.map((s) => ({ server: s, ports: portsOf(s.id) })));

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
  // #44: a page opened for one server (Telemetry after Start) scrolls to that server
  const params = useRouteParams();
  useEffect(() => {
    if (!params.server) return;
    const el = [...document.querySelectorAll<HTMLElement>("[data-server-id]")].find(
      (x) => x.dataset.serverId === params.server,
    );
    el?.scrollIntoView?.({ block: "start" });
  }, [page, params.server]);
  /** #44: after a successful Start, show the Telemetry page of that traffic (an option). */
  const afterStart = (serverId: string, group?: string) => {
    if (!getOpenTelemetry()) return;
    if (!viewPrefs.multi && viewPrefs.primary !== serverId) {
      updateView({ ...viewPrefs, primary: serverId });
    } else if (viewPrefs.multi && !shownIds.includes(serverId)) {
      updateView({ ...viewPrefs, shown: [...new Set([...shownIds, serverId])] });
    }
    navigate("telemetry", { server: serverId, group });
  };
  const errorCount = events.filter(
    (e) => e.severity === "error" && inView(e, shownIds, false),
  ).length;

  const needsConnection = (
    <section className="card" aria-label="Not connected">
      <p>
        No TRex server connected.{" "}
        <a href={hrefFor("server")}>Connect one on the Server page</a>.
      </p>
    </section>
  );

  return (
    <div className="app">
      <header className="topbar">
        <h1>TRex GUI</h1>
        {headerModes.length > 0 && (
          <span className="badge" title="TRex mode of the servers shown">
            {headerModes.join(" + ")}
          </span>
        )}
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
        <ViewSelector
          connected={connected}
          prefs={viewPrefs}
          shown={shownIds}
          onChange={updateView}
        />
        {!live.online && <span className="pill warn">live updates offline</span>}
        {connected.length > 0 && (
          <StopAllButton targets={stopTargets} busy={busy} onStop={requestStop} />
        )}
        <div className="topbar-end">
          {/* Swagger UI of the bridge (#47) */}
          <a
            className="api-docs-link"
            href={API_DOCS_URL}
            target="_blank"
            rel="noopener noreferrer"
            title="REST API documentation of the GUI server (Swagger UI), in a new tab"
          >
            API docs
          </a>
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
        </div>
      </header>
      <main className="content" ref={mainRef} tabIndex={-1} aria-label={`${page} page`}>
        {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
        {page === "server" && (
          <ServerDatabase
            servers={servers}
            shown={shownIds}
            onChanged={refreshServers}
            onConnected={(s) => {
              // a newly connected server becomes the one shown (single view)
              if (!viewPrefs.multi) updateView({ ...viewPrefs, primary: s.id });
              else updateView({ ...viewPrefs, shown: [...new Set([...shownIds, s.id])] });
              loadEventHistory();
            }}
            onFailed={(e) => {
              logLocal(e);
              loadEventHistory(); // the bridge recorded the failed attempt
            }}
          />
        )}
        {page === "server" && (
          <TimeRefCard
            info={timeRef}
            onChanged={() => {
              reloadTimeRef();
              loadEventHistory();
            }}
          />
        )}
        {/* host network from DHCP (#50): servers in view whose TRex host has a daemon */}
        {page === "server" &&
          shown
            .filter((s) => s.daemon)
            .map((s) => (
              <HostNetworkCard
                key={s.id}
                server={s}
                ports={portsOf(s.id)}
                onPortsChanged={() => void refreshPorts(s.id)}
              />
            ))}
        {page === "server" && connected.length > 0 && (
          <p className="muted">
            Next: acquire ports and start traffic on the{" "}
            <a href={hrefFor("traffic")}>Traffic Profile page</a>.
          </p>
        )}
        {page !== "server" &&
          page !== "logs" &&
          page !== "reports" &&
          shown.length === 0 &&
          needsConnection}
        {page === "traffic" &&
          shown.map((s) => {
            const ports = portsOf(s.id);
            const sel = selectedOf(s.id);
            const srv = api.server(s.id);
            const ids = [s.id];
            const astf = s.info?.mode === "ASTF";
            const allIds = ports.map((p) => p.port_id);
            return (
              <ServerSection key={s.id} server={s} multi={multi} onChanged={refreshServers}>
                <PortsPanel
                  ports={ports}
                  groups={astf ? undefined : s.effective_port_groups}
                  astf={astf}
                  names={portNames(s)}
                  selected={sel}
                  onSelect={(next) => setSelection((m) => ({ ...m, [s.id]: next }))}
                  busy={busy}
                  onAcquire={(p, force) => run(ids, () => srv.acquire(p, force))}
                  onRelease={(p) => run(ids, () => srv.release(p))}
                  onServiceMode={(p, on) => run(ids, () => srv.serviceMode(p, on))}
                  onRename={(p, name) =>
                    run(ids, () => api.setPortSettings(s.id, p, { name }).then(refreshServers))
                  }
                  onDiscovery={(p, on) =>
                    run(ids, () =>
                      api.setPortSettings(s.id, p, { discovery: on }).then(refreshServers),
                    )
                  }
                />
                {/* ASTF (#8): one profile for the whole server, no port groups */}
                {astf && ports.length > 0 && (
                  <AstfTrafficPanel
                    serverId={s.id}
                    ports={ports}
                    busy={busy}
                    onAcquireAll={() => run(ids, () => srv.acquire(allIds, false))}
                    onLoadProfile={(req: ProfileRequest) => run(ids, () => srv.loadProfile(req))}
                    onClearProfile={() => run(ids, () => srv.removeStreams(allIds))}
                    onStart={(req) =>
                      void run(ids, () => srv.astfStart(req)).then((ok) => ok && afterStart(s.id))
                    }
                    onStop={() => {
                      const t = planStop(s, ports);
                      if (t) requestStop([t]);
                    }}
                    onUpdate={(mult) => run(ids, () => srv.update(allIds, String(mult)))}
                  />
                )}
                {/* groups need the port list (#21); it arrives right after connecting */}
                {!astf && ports.length > 0 && (
                  <PortGroupsEditor
                    ports={ports}
                    names={portNames(s)}
                    groups={s.effective_port_groups}
                    isDefault={s.port_groups === null}
                    busy={busy}
                    onSave={(g) => api.setPortGroups(s.id, g).then(refreshServers)}
                  />
                )}
                {!astf &&
                  ports.length > 0 &&
                  s.effective_port_groups.map((g) => (
                    <TrafficPanel
                      key={g.name}
                      serverId={s.id}
                      group={g}
                      ports={ports}
                      names={portNames(s)}
                      busy={busy}
                      onAcquire={(p) => run(ids, () => srv.acquire(p, false))}
                      onLoadProfile={(req: ProfileRequest) => run(ids, () => srv.loadProfile(req))}
                      onRemoveStreams={(p) => run(ids, () => srv.removeStreams(p))}
                      onStart={(req) =>
                        void run(ids, () => srv.start(req)).then(
                          (ok) => ok && afterStart(s.id, g.name),
                        )
                      }
                      onStop={(p) => {
                        const t = planStop(s, ports.filter((x) => p.includes(x.port_id)));
                        if (t) requestStop([t]);
                      }}
                      onPause={(p) => run(ids, () => srv.pause(p))}
                      onResume={(p) => run(ids, () => srv.resume(p))}
                      onUpdate={(p, mult) => run(ids, () => srv.update(p, mult))}
                    />
                  ))}
              </ServerSection>
            );
          })}
        {page === "telemetry" && shown.length > 0 && (
          <div className={multi ? "multi-grid" : undefined}>
            {shown.map((s) => {
              const l = live.byServer[s.id] ?? EMPTY_SERVER_LIVE;
              const focus =
                params.server === s.id && params.group && s.info?.mode !== "ASTF"
                  ? (s.effective_port_groups.find((g) => g.name === params.group) ?? null)
                  : null;
              return (
                <Fragment key={s.id}>
                  <ServerSection server={s} multi={multi} onChanged={refreshServers}>
                    <TelemetryPanel
                      stats={l.stats}
                      history={l.history}
                      pgids={l.pgids}
                      mode={s.info?.mode}
                      astf={l.astf}
                      busy={busy}
                      onClearStats={() => run([s.id], () => api.server(s.id).clearStats())}
                      focus={focus}
                      onShowAll={() => navigate("telemetry", { server: s.id })}
                    />
                  </ServerSection>
                </Fragment>
              );
            })}
          </div>
        )}
        {page === "reports" && (
          <ReportsPage refreshKey={servers.map((x) => x.recording?.id ?? "-").join(",")} />
        )}
        {page === "logs" && (
          <EventLog
            events={events}
            onClear={clearEvents}
            serverNames={serverNames}
            shownServers={shownIds}
            clock={timeRef?.status}
          />
        )}
      </main>
      {stopConfirm && (
        <StopTakeoverDialog
          targets={stopConfirm}
          onCancel={() => setStopConfirm(null)}
          onConfirm={() => {
            const t = stopConfirm;
            setStopConfirm(null);
            void doStop(t, true);
          }}
        />
      )}
    </div>
  );
}
