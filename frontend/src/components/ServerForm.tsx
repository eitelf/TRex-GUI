// Add or edit a saved TRex server (#18). Every entry has a human name for easy reference.
import { useState, type FormEvent } from "react";

import type { ServerEntryIn } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

export const EMPTY_ENTRY: ServerEntryIn = {
  name: "",
  host: "",
  sync_port: 4501,
  async_port: 4500,
  username: "trex-gui",
  sync_timeout: null,
};

interface Props {
  initial?: ServerEntryIn;
  submitLabel: string;
  onSubmit: (entry: ServerEntryIn) => Promise<unknown>;
  onCancel: () => void;
}

export function ServerForm({ initial = EMPTY_ENTRY, submitLabel, onSubmit, onCancel }: Props) {
  const [e, setE] = useState<ServerEntryIn>(initial);
  const [timeout, setTimeoutText] = useState(initial.sync_timeout ? String(initial.sync_timeout) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const set = <K extends keyof ServerEntryIn>(k: K, v: ServerEntryIn[K]) =>
    setE((cur) => ({ ...cur, [k]: v }));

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
