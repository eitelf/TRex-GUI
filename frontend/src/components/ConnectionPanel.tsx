import { useState, type FormEvent } from "react";

import { api } from "../api/client";
import type { ConnectionConfig, ServerInfo } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

const STORAGE_KEY = "trex-gui.connection";

export const DEFAULT_CONFIG: ConnectionConfig = {
  host: "127.0.0.1",
  sync_port: 4501,
  async_port: 4500,
  username: "trex-gui",
  sync_timeout: null,
  async_timeout: null,
};

function loadLast(): ConnectionConfig {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) return { ...DEFAULT_CONFIG, ...(JSON.parse(raw) as Partial<ConnectionConfig>) };
  } catch {
    /* storage unavailable or corrupt */
  }
  return DEFAULT_CONFIG;
}

function saveLast(cfg: ConnectionConfig): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
  } catch {
    /* storage unavailable */
  }
}

interface Props {
  server: ServerInfo | null;
  config: ConnectionConfig | null;
  onConnected: (server: ServerInfo, cfg: ConnectionConfig) => void;
  onDisconnected: () => void;
  onFailed?: (err: unknown) => void;
}

export function ConnectionPanel({ server, config, onConnected, onDisconnected, onFailed }: Props) {
  const [cfg, setCfg] = useState<ConnectionConfig>(loadLast);
  const [timeout, setTimeoutText] = useState(cfg.sync_timeout ? String(cfg.sync_timeout) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);

  const set = <K extends keyof ConnectionConfig>(k: K, v: ConnectionConfig[K]) =>
    setCfg((c) => ({ ...c, [k]: v }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const t = timeout.trim() === "" ? null : Number(timeout);
    const body: ConnectionConfig = { ...cfg, sync_timeout: t, async_timeout: t };
    setBusy(true);
    setError(null);
    try {
      const info = await api.connect(body);
      saveLast(body);
      onConnected(info, body);
    } catch (err) {
      setError(explainError(err));
      onFailed?.(err);
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    try {
      await api.disconnect();
    } catch (err) {
      setError(explainError(err));
    } finally {
      setBusy(false);
      onDisconnected();
    }
  }

  if (server) {
    const facts: [string, string | number][] = [
      ["Host", `${server.host}:${config?.sync_port ?? 4501}`],
      ["User", config?.username ?? "—"],
      ["Version", server.version],
      ["Build date", server.build_date ?? "—"],
      ["Mode", server.mode],
      ["Ports", server.port_count],
      ["Core type", server.core_type ?? "—"],
      ["DP cores", server.dp_core_count ?? "—"],
    ];
    return (
      <section className="card" aria-label="Connection">
        <div className="card-head">
          <h2>Server</h2>
          <button type="button" onClick={disconnect} disabled={busy}>
            Disconnect
          </button>
        </div>
        <dl className="facts">
          {facts.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd data-testid={k === "Version" ? "server-version" : undefined}>{v}</dd>
            </div>
          ))}
        </dl>
        {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
      </section>
    );
  }

  return (
    <section className="card" aria-label="Connection">
      <h2>Connect to TRex</h2>
      <form className="form-grid" onSubmit={submit}>
        <label>
          Host
          <input
            required
            value={cfg.host}
            onChange={(e) => set("host", e.target.value.trim())}
            placeholder="hostname or IP"
          />
        </label>
        <label>
          RPC port
          <input
            type="number"
            min={1}
            max={65535}
            required
            value={cfg.sync_port}
            onChange={(e) => set("sync_port", Number(e.target.value))}
          />
        </label>
        <label>
          Async port
          <input
            type="number"
            min={1}
            max={65535}
            required
            value={cfg.async_port}
            onChange={(e) => set("async_port", Number(e.target.value))}
          />
        </label>
        <label>
          Username
          <input required value={cfg.username} onChange={(e) => set("username", e.target.value)} />
        </label>
        <label>
          Timeout (s)
          <input
            type="number"
            min={1}
            step="any"
            value={timeout}
            placeholder="default"
            onChange={(e) => setTimeoutText(e.target.value)}
          />
        </label>
        <div className="form-actions">
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Connecting…" : "Connect"}
          </button>
        </div>
      </form>
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </section>
  );
}
