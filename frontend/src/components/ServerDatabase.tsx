// Server page (#18): the bridge's server database (shared by everyone using this GUI) with
// connect/disconnect, add, edit and delete, plus details of the servers currently shown.
import { useState } from "react";

import { api } from "../api/client";
import type { ServerEntryIn, ServerState } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ConfirmDialog } from "./ConfirmDialog";
import { ErrorBanner } from "./ErrorBanner";
import { ServerForm } from "./ServerForm";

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
});

export function ServerDatabase({ servers, shown, onChanged, onConnected, onFailed }: Props) {
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<ServerState | null>(null);
  const [deleting, setDeleting] = useState<ServerState | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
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

  const details = servers.filter((s) => s.connected && shown.includes(s.id));

  return (
    <>
      <section className="card" aria-label="Server database">
        <div className="card-head">
          <h2>Servers</h2>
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
            No servers saved yet. Add a TRex server with a name you will recognise; it is kept
            for everyone using this GUI.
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
                      title={s.last_connected_at ? new Date(s.last_connected_at * 1000).toLocaleString() : ""}
                    >
                      {formatWhen(s.last_connected_at)}
                    </td>
                    <td>
                      {s.connected ? (
                        <span className="status-ok">● Connected · {s.info?.version}</span>
                      ) : (
                        <span className="muted">○ Disconnected</span>
                      )}
                    </td>
                    <td className="row end">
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
                          className="primary"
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
