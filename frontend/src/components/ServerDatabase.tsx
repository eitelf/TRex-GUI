// Server page (#18): the bridge's server database (shared by everyone using this GUI) with
// connect/disconnect, add, edit and delete, plus details of the servers currently shown.
import { useEffect, useState } from "react";

import { api, ApiError } from "../api/client";
import type { DaemonStatus, ServerEntryIn, ServerState, TrexMode } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ConfirmDialog } from "./ConfirmDialog";
import { ErrorBanner } from "./ErrorBanner";
import { ServerForm } from "./ServerForm";
import { ServerListFile } from "./ServerListFile";
import { TrexConfigEditor } from "./TrexConfigEditor";

interface Props {
  servers: ServerState[];
  shown: string[];
  onChanged: () => void;
  onConnected: (server: ServerState) => void;
  onFailed: (err: unknown) => void;
}

export function formatWhen(epoch: number | null, now = Date.now()): string {
  if (!epoch) return "never";
  const s = Math.max(0, Math.round(now / 1000 - epoch));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(epoch * 1000).toLocaleDateString();
}

const toEntry = (s: ServerState): ServerEntryIn => ({
  name: s.name,
  host: s.host,
  sync_port: s.sync_port,
  async_port: s.async_port,
  username: s.username,
  sync_timeout: s.sync_timeout,
  daemon: s.daemon ?? null,
});

/** "Running · STL", "Stopped", "Daemon unreachable", "—" (not managed) (#30) */
export function trexStateText(s: Pick<ServerState, "daemon" | "daemon_status">): string {
  if (!s.daemon) return "—";
  const d: DaemonStatus | null = s.daemon_status;
  if (!d) return "checking…";
  if (!d.reachable) return "Daemon unreachable";
  if (d.running) return d.mode ? `Running · ${d.mode}` : `${d.state ?? "Running"}`;
  return "Stopped";
}

/** Where the platform config of the next start comes from (#41). */
export function configText(s: Pick<ServerState, "daemon" | "daemon_status">): string | null {
  if (!s.daemon || !s.daemon_status?.reachable) return null;
  if (s.daemon.trex_config) return "Config: GUI";
  switch (s.daemon_status.config) {
    case "host":
      return "Config: host file";
    case "missing":
      return "No TRex config";
    default:
      return null;
  }
}

const MODES: TrexMode[] = ["STL", "ASTF"];

export function ServerDatabase({ servers, shown, onChanged, onConnected, onFailed }: Props) {
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<ServerState | null>(null);
  const [deleting, setDeleting] = useState<ServerState | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [starting, setStarting] = useState<{ id: string; mode: TrexMode } | null>(null);
  const [stopping, setStopping] = useState<ServerState | null>(null);
  // restart TRex to apply a changed config (#51); saved: asked right after "Save and restart"
  const [restarting, setRestarting] = useState<{ id: string; saved: boolean } | null>(null);
  const [log, setLog] = useState<{ server: string; text: string } | null>(null);
  // TRex platform config editor (#41); `missing`: opened because a start found no config
  const [configOf, setConfigOf] = useState<{ id: string; missing: boolean } | null>(null);

  // managed servers whose TRex state is not known yet: ask their daemon once (#30); the
  // bridge refreshes it every few seconds while a browser is open
  const unknown = servers
    .filter((x) => x.daemon && !x.daemon_status)
    .map((x) => x.id)
    .join(",");
  useEffect(() => {
    for (const id of unknown.split(",").filter(Boolean))
      api
        .server(id)
        .daemonStatus()
        .then(onChanged)
        .catch(() => undefined);
  }, [unknown, onChanged]);
  const [error, setError] = useState<(Explained & { server: string }) | null>(null);

  async function act(s: ServerState, fn: () => Promise<unknown>) {
    setBusy(s.id);
    setError(null);
    try {
      await fn();
      return true;
    } catch (e) {
      setError({ ...explainError(e), server: s.name });
      onFailed(e);
      return false;
    } finally {
      setBusy(null);
      onChanged();
    }
  }

  const connect = async (s: ServerState) => {
    if (await act(s, () => api.server(s.id).connect())) onConnected(s);
  };

  // start TRex in a mode, then connect (the bridge does both) (#30). Without a TRex config on
  // the host, the guided setup opens instead of an error (#41).
  const start = async (s: ServerState, mode: TrexMode) => {
    setStarting({ id: s.id, mode });
    setBusy(s.id);
    setError(null);
    try {
      await api.server(s.id).daemonStart(mode);
      onConnected(s);
    } catch (e) {
      if (e instanceof ApiError && e.code === "trex_config_missing") {
        setConfigOf({ id: s.id, missing: true });
      } else {
        setError({ ...explainError(e), server: s.name });
        onFailed(e);
      }
    } finally {
      setStarting(null);
      setBusy(null);
      onChanged();
    }
  };

  // stop TRex, start it again in the mode it ran in, connect (#51)
  const restart = async (s: ServerState) => {
    const mode = s.daemon_status?.mode ?? s.daemon?.mode ?? "STL";
    setStarting({ id: s.id, mode });
    if (await act(s, () => api.server(s.id).daemonRestart(mode))) onConnected(s);
    setStarting(null);
  };

  const showLog = async (s: ServerState) => {
    await act(s, async () => {
      const r = await api.server(s.id).daemonLog();
      setLog({ server: s.name, text: r.log || "(empty)" });
    });
  };

  const details = servers.filter((s) => s.connected && shown.includes(s.id));

  return (
    <>
      <section className="card" aria-label="Server database">
        <div className="card-head">
          <h2>Servers</h2>
          <ServerListFile onChanged={onChanged} />
          <button
            type="button"
            className="primary"
            onClick={() => {
              setEditing(null);
              setAdding(true);
            }}
          >
            Add server
          </button>
        </div>
        {adding && (
          <ServerForm
            submitLabel="Save server"
            onCancel={() => setAdding(false)}
            onSubmit={async (entry) => {
              await api.createServer(entry);
              setAdding(false);
              onChanged();
            }}
          />
        )}
        {servers.length === 0 ? (
          <p className="muted">
            No servers saved yet. Add a TRex server with a name you will recognise; it is kept for
            everyone using this GUI.
          </p>
        ) : (
          <div className="table-wrap">
            <table aria-label="Saved servers">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Address</th>
                  <th>User</th>
                  <th>Last connected</th>
                  <th>TRex</th>
                  <th>Status</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {servers.map((s) => (
                  <tr key={s.id} data-testid={`server-${s.name}`}>
                    <td>
                      <strong>{s.name}</strong>
                    </td>
                    <td className="mono">
                      {s.host}:{s.sync_port}
                      {s.async_port !== s.sync_port - 1 && `/${s.async_port}`}
                    </td>
                    <td>{s.username}</td>
                    <td
                      title={
                        s.last_connected_at
                          ? new Date(s.last_connected_at * 1000).toLocaleString()
                          : ""
                      }
                    >
                      {formatWhen(s.last_connected_at)}
                    </td>
                    <td title={s.daemon_status?.message ?? undefined}>
                      <span
                        data-testid={`trex-state-${s.name}`}
                        className={
                          s.daemon_status?.running
                            ? "status-ok"
                            : s.daemon && s.daemon_status && !s.daemon_status.reachable
                              ? "warn-text"
                              : "muted"
                        }
                      >
                        {trexStateText(s)}
                      </span>
                      {configText(s) && (
                        <div
                          className={
                            s.daemon_status?.config === "missing" && !s.daemon?.trex_config
                              ? "warn-text small"
                              : "muted small"
                          }
                          data-testid={`trex-config-${s.name}`}
                        >
                          {configText(s)}
                        </div>
                      )}
                      {s.config_pending && (
                        <div
                          className="warn-text small"
                          data-testid={`trex-config-pending-${s.name}`}
                          title="TRex reads its config only at the start"
                        >
                          ▲ Config changed: restart TRex to apply
                        </div>
                      )}
                    </td>
                    <td>
                      {s.connected ? (
                        <span className="status-ok">● Connected · {s.info?.version}</span>
                      ) : (
                        <span className="muted">○ Disconnected</span>
                      )}
                    </td>
                    <td className="row end">
                      {s.daemon &&
                        s.daemon_status?.reachable &&
                        !s.daemon_status.running &&
                        [s.daemon.mode, ...MODES.filter((m) => m !== s.daemon!.mode)].map((m) => (
                          <button
                            key={m}
                            type="button"
                            className={m === s.daemon!.mode ? "primary" : undefined}
                            disabled={busy === s.id}
                            onClick={() => start(s, m)}
                          >
                            {starting?.id === s.id && starting.mode === m
                              ? `Starting ${m}…`
                              : `Start ${m}`}
                          </button>
                        ))}
                      {s.daemon && s.daemon_status?.running && s.config_pending && (
                        <button
                          type="button"
                          className="primary"
                          disabled={busy === s.id}
                          onClick={() => setRestarting({ id: s.id, saved: false })}
                        >
                          {starting?.id === s.id ? "Restarting…" : "Restart TRex"}
                        </button>
                      )}
                      {s.daemon && s.daemon_status?.running && (
                        <button
                          type="button"
                          className="danger-outline"
                          disabled={busy === s.id}
                          onClick={() => setStopping(s)}
                        >
                          Stop TRex
                        </button>
                      )}
                      {s.daemon && s.daemon_status?.reachable && (
                        <button
                          type="button"
                          className={
                            s.daemon_status.config === "missing" && !s.daemon.trex_config
                              ? "primary"
                              : undefined
                          }
                          disabled={busy === s.id}
                          onClick={() => setConfigOf({ id: s.id, missing: false })}
                        >
                          {s.daemon_status.config === "missing" && !s.daemon.trex_config
                            ? "Set up TRex config"
                            : "TRex config"}
                        </button>
                      )}
                      {s.daemon && s.daemon_status?.reachable && (
                        <button type="button" disabled={busy === s.id} onClick={() => showLog(s)}>
                          TRex log
                        </button>
                      )}
                      {s.connected ? (
                        <button
                          type="button"
                          disabled={busy === s.id}
                          onClick={() => act(s, () => api.server(s.id).disconnect())}
                        >
                          Disconnect
                        </button>
                      ) : (
                        <button
                          type="button"
                          className={s.daemon && !s.daemon_status?.running ? undefined : "primary"}
                          disabled={busy === s.id}
                          onClick={() => connect(s)}
                        >
                          {busy === s.id ? "Connecting…" : "Connect"}
                        </button>
                      )}
                      <button
                        type="button"
                        aria-label={`Edit ${s.name}`}
                        onClick={() => {
                          setAdding(false);
                          setEditing(s);
                        }}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="danger-outline"
                        aria-label={`Delete ${s.name}`}
                        onClick={() => setDeleting(s)}
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {editing && (
          <ServerForm
            key={editing.id}
            initial={toEntry(editing)}
            submitLabel={`Save changes to ${editing.name}`}
            onCancel={() => setEditing(null)}
            onSubmit={async (entry) => {
              await api.updateServer(editing.id, entry);
              setEditing(null);
              onChanged();
            }}
          />
        )}
        {error && (
          <ErrorBanner
            error={{ ...error, title: `${error.server}: ${error.title}` }}
            onClose={() => setError(null)}
          />
        )}
      </section>

      {details.map((s) => (
        <section key={s.id} className="card" aria-label={`Server details ${s.name}`}>
          <h2>{s.name}</h2>
          <dl className="facts">
            {(
              [
                ["Host", `${s.host}:${s.sync_port}`],
                ["User", s.username],
                ["Version", s.info?.version ?? "—"],
                ["Build date", s.info?.build_date ?? "—"],
                ["Mode", s.info?.mode ?? "—"],
                ["Ports", s.info?.port_count ?? "—"],
                ["Core type", s.info?.core_type ?? "—"],
                ["DP cores", s.info?.dp_core_count ?? "—"],
              ] as [string, string | number][]
            ).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd data-testid={k === "Version" ? `server-version-${s.name}` : undefined}>{v}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}

      {restarting &&
        (() => {
          const s = servers.find((x) => x.id === restarting.id);
          if (!s) return null;
          const mode = s.daemon_status?.mode ?? s.daemon?.mode ?? "STL";
          return (
            <ConfirmDialog
              title={`Restart TRex on "${s.name}"?`}
              confirmLabel="Restart TRex"
              cancelLabel={restarting.saved ? "Later" : "Cancel"}
              onCancel={() => setRestarting(null)}
              onConfirm={() => {
                setRestarting(null);
                void restart(s);
              }}
            >
              {restarting.saved && <p>The TRex config is saved. TRex uses it after a restart.</p>}
              <p>
                TRex stops and starts again in {mode} mode with the saved config. All traffic stops
                and every session ends, also those of other users or tools. This GUI connects
                again.
              </p>
            </ConfirmDialog>
          );
        })()}

      {stopping && (
        <ConfirmDialog
          title={`Stop TRex on "${stopping.name}"?`}
          confirmLabel="Stop TRex"
          onCancel={() => setStopping(null)}
          onConfirm={async () => {
            const s = stopping;
            setStopping(null);
            await act(s, () => api.server(s.id).daemonStop());
          }}
        >
          <p>
            TRex is shut down on the host: all traffic stops and every session ends, also those of
            other users or tools. This GUI disconnects first.
          </p>
        </ConfirmDialog>
      )}

      {log && (
        <div className="overlay">
          <div
            className="dialog dialog-wide"
            role="dialog"
            aria-modal="true"
            aria-label={`TRex log ${log.server}`}
          >
            <h3>TRex log · {log.server}</h3>
            <pre className="log-text" tabIndex={0}>
              {log.text}
            </pre>
            <div className="row end">
              <button type="button" onClick={() => setLog(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {configOf &&
        (() => {
          const s = servers.find((x) => x.id === configOf.id);
          if (!s) return null;
          return (
            <TrexConfigEditor
              key={s.id}
              server={s}
              missing={configOf.missing}
              onClose={() => setConfigOf(null)}
              onSaved={(mode, restartNow) => {
                setConfigOf(null);
                onChanged();
                if (mode) void start(s, mode);
                if (restartNow) setRestarting({ id: s.id, saved: true });
              }}
            />
          );
        })()}

      {deleting && (
        <ConfirmDialog
          title={`Delete server "${deleting.name}"?`}
          confirmLabel="Delete"
          onCancel={() => setDeleting(null)}
          onConfirm={async () => {
            const s = deleting;
            setDeleting(null);
            await act(s, () => api.deleteServer(s.id));
          }}
        >
          <p>
            The entry is removed for everyone using this GUI.
            {deleting.connected &&
              " It is disconnected first: traffic this GUI started on it is stopped and its ports are released."}
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
