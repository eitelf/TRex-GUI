// Add or edit a saved TRex server (#18). Every entry has a human name for easy reference.
import { useState, type FormEvent } from "react";

import type { DaemonSettings, ServerEntryIn, TrexMode } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

export const EMPTY_ENTRY: ServerEntryIn = {
  name: "",
  host: "",
  sync_port: 4501,
  async_port: 4500,
  username: "trex-gui",
  sync_timeout: null,
  daemon: null,
};

/** Defaults when "TRex daemon" is ticked (#30). */
export const DEFAULT_DAEMON: DaemonSettings = {
  port: 8090,
  mode: "ASTF", // default mode (#34)
  cfg: null,
  cores: null,
  software: false,
  extra_args: "",
  trex_config: null,
};

interface Props {
  initial?: ServerEntryIn;
  submitLabel: string;
  onSubmit: (entry: ServerEntryIn) => Promise<unknown>;
  onCancel: () => void;
}

export function ServerForm({ initial = EMPTY_ENTRY, submitLabel, onSubmit, onCancel }: Props) {
  const [e, setE] = useState<ServerEntryIn>(initial);
  const [timeout, setTimeoutText] = useState(
    initial.sync_timeout ? String(initial.sync_timeout) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const set = <K extends keyof ServerEntryIn>(k: K, v: ServerEntryIn[K]) =>
    setE((cur) => ({ ...cur, [k]: v }));
  const d = e.daemon ?? null;
  const setD = <K extends keyof DaemonSettings>(k: K, v: DaemonSettings[K]) =>
    setE((cur) => ({ ...cur, daemon: { ...(cur.daemon ?? DEFAULT_DAEMON), [k]: v } }));

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        ...e,
        name: e.name.trim() || e.host.trim(),
        host: e.host.trim(),
        sync_timeout: timeout.trim() === "" ? null : Number(timeout),
      });
    } catch (err) {
      setError(explainError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card server-form" onSubmit={submit} aria-label={submitLabel}>
      <div className="form-grid">
        <label>
          Name
          <input
            value={e.name}
            maxLength={64}
            placeholder="e.g. Lab rack 3"
            onChange={(x) => set("name", x.target.value)}
          />
        </label>
        <label>
          Host
          <input
            required
            value={e.host}
            placeholder="hostname or IP"
            onChange={(x) => set("host", x.target.value)}
          />
        </label>
        <label>
          RPC port
          <input
            type="number"
            min={1}
            max={65535}
            required
            value={e.sync_port}
            onChange={(x) => set("sync_port", Number(x.target.value))}
          />
        </label>
        <label>
          Async port
          <input
            type="number"
            min={1}
            max={65535}
            required
            value={e.async_port}
            onChange={(x) => set("async_port", Number(x.target.value))}
          />
        </label>
        <label>
          Username
          <input required value={e.username} onChange={(x) => set("username", x.target.value)} />
        </label>
        <label>
          Timeout (s)
          <input
            type="number"
            min={1}
            step="any"
            value={timeout}
            placeholder="default"
            onChange={(x) => setTimeoutText(x.target.value)}
          />
        </label>
      </div>
      <p className="muted small">Leave the name empty to use the host as name.</p>
      <fieldset className="group">
        <legend>Start and stop TRex from this GUI</legend>
        <label className="check">
          <input
            type="checkbox"
            checked={d !== null}
            onChange={(x) => set("daemon", x.target.checked ? { ...DEFAULT_DAEMON } : null)}
          />
          TRex daemon runs on this host (trex_daemon_server)
        </label>
        {d && (
          <>
            <div className="form-grid">
              <label>
                Daemon port
                <input
                  type="number"
                  min={1}
                  max={65535}
                  required
                  value={d.port}
                  onChange={(x) => setD("port", Number(x.target.value))}
                />
              </label>
              <label>
                Default mode
                <select value={d.mode} onChange={(x) => setD("mode", x.target.value as TrexMode)}>
                  <option value="STL">Stateless (STL)</option>
                  <option value="ASTF">Advanced Stateful (ASTF)</option>
                </select>
              </label>
              <label title={d.trex_config ? "Not used: the GUI keeps a TRex config" : undefined}>
                Config file on the host
                <input
                  value={d.cfg ?? ""}
                  placeholder="/etc/trex_cfg.yaml"
                  disabled={!!d.trex_config}
                  spellCheck={false}
                  onChange={(x) =>
                    setD("cfg", x.target.value.trim() === "" ? null : x.target.value)
                  }
                />
              </label>
              <label>
                Cores (-c)
                <input
                  type="number"
                  min={1}
                  max={128}
                  value={d.cores ?? ""}
                  placeholder="TRex default"
                  onChange={(x) =>
                    setD("cores", x.target.value === "" ? null : Number(x.target.value))
                  }
                />
              </label>
              <label className="span-2">
                More TRex arguments
                <input
                  value={d.extra_args}
                  placeholder="e.g. --vlan"
                  spellCheck={false}
                  onChange={(x) => setD("extra_args", x.target.value)}
                />
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={d.software}
                  onChange={(x) => setD("software", x.target.checked)}
                />
                Software mode (--software, any NIC)
              </label>
            </div>
            <p className="muted small">
              The daemon starts <code>t-rex-64 -i</code> with these options (plus{" "}
              <code>--astf</code> in ASTF mode). Install it on the TRex host as described in the
              wiki page{" "}
              <a href="https://github.com/eitelf/TRex-GUI/wiki/Install-TRex" target="_blank" rel="noreferrer">
                Install TRex
              </a>
              .
            </p>
            <p className="muted small">
              {d.trex_config
                ? "The GUI keeps a TRex config for this server and sends it to the host at each start. Change it with the TRex config button in the server list."
                : "No TRex config on the host? After you save, use Set up TRex config in the server list: the GUI guides you and keeps the config."}
            </p>
          </>
        )}
      </fieldset>
      <div className="row">
        <button type="submit" className="primary" disabled={busy}>
          {submitLabel}
        </button>
        <button type="button" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </form>
  );
}
