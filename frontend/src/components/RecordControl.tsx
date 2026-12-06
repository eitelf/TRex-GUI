// Record a test (#31): the GUI server samples the server every second (also with no browser
// open) until Stop; then the PDF report is rendered and listed on the Reports page.
import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { ReportInfo, ServerState } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { hrefFor } from "../lib/router";
import { ErrorBanner } from "./ErrorBanner";

/** "1:05" / "1:02:03" */
export function elapsed(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

type RecordForm = { title: string; note: string; traffic: boolean };

export function RecordControl({
  server,
  onChanged,
}: {
  server: ServerState;
  onChanged: () => void;
}) {
  const rec = server.recording;
  const [form, setForm] = useState<RecordForm | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  const [done, setDone] = useState<ReportInfo | null>(null);
  const [now, setNow] = useState(() => Date.now() / 1000);

  useEffect(() => {
    if (!rec) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [rec]);

  async function call(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      return true;
    } catch (e) {
      setError(explainError(e));
      return false;
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <div className="record-control" aria-label={`Recording ${server.name}`} role="group">
      {rec ? (
        <>
          <span className="recording-pill" data-testid={`recording-${server.name}`}>
            <span className="rec-dot" aria-hidden="true" /> Recording · {rec.title} ·{" "}
            {elapsed(now - rec.started_at)}
          </span>
          <button
            type="button"
            className="danger"
            disabled={busy}
            onClick={() => call(async () => setDone(await api.server(server.id).recordingStop()))}
          >
            {busy ? "Creating report…" : "Stop and create report"}
          </button>
        </>
      ) : form ? (
        <form
          className="record-form"
          onSubmit={(e) => {
            e.preventDefault();
            void call(async () => {
              await api.server(server.id).recordingStart(form.title, form.note, form.traffic);
              setForm(null);
              setDone(null);
            });
          }}
        >
          <label>
            Test name
            <input
              value={form.title}
              maxLength={120}
              autoFocus
              placeholder="e.g. Pull uplink cable A"
              onChange={(e) => setForm({ ...form, title: e.target.value })}
            />
          </label>
          <label className="grow">
            Note for the report
            <input
              value={form.note}
              maxLength={2000}
              placeholder="what you will do, e.g. unplug port 1 after ~30 s"
              onChange={(e) => setForm({ ...form, note: e.target.value })}
            />
          </label>
          <label
            className="check"
            title="Starts loaded traffic that is not running now (with its last rate) and stops it when the recording ends"
          >
            <input
              type="checkbox"
              checked={form.traffic}
              onChange={(e) => setForm({ ...form, traffic: e.target.checked })}
            />
            Start loaded traffic now, stop it at the end
          </label>
          <button type="submit" className="primary" disabled={busy}>
            Start recording
          </button>
          <button type="button" onClick={() => setForm(null)}>
            Cancel
          </button>
        </form>
      ) : (
        <>
          <button
            type="button"
            disabled={!server.connected}
            title={server.connected ? undefined : "Connect the server first"}
            onClick={() => setForm({ title: "", note: "", traffic: true })}
          >
            <span className="rec-dot" aria-hidden="true" /> Record test…
          </button>
          {done && (
            <span className="muted small" data-testid={`report-ready-${server.name}`}>
              Report ready: <a href={api.reportPdfUrl(done.id)}>{done.title} (PDF)</a> · all reports
              on the <a href={hrefFor("reports")}>Reports page</a>
            </span>
          )}
        </>
      )}
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </div>
  );
}
