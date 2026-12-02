// Reports page (#31): finished test reports kept on the GUI server, with PDF download.
import { useCallback, useEffect, useState } from "react";

import { api } from "../api/client";
import type { ReportInfo } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ConfirmDialog } from "./ConfirmDialog";
import { ErrorBanner } from "./ErrorBanner";
import { elapsed } from "./RecordControl";

export function fmtMs(ms: number): string {
  if (!ms) return "—";
  return ms >= 10_000 ? `${(ms / 1000).toFixed(2)} s` : `${ms.toFixed(1)} ms`;
}

export function fmtUs(us: number | null): string {
  if (us === null) return "—";
  return us >= 1000 ? `${(us / 1000).toFixed(2)} ms` : `${Math.round(us)} µs`;
}

export function ReportsPage({ refreshKey }: { refreshKey: string }) {
  const [reports, setReports] = useState<ReportInfo[] | null>(null);
  const [error, setError] = useState<Explained | null>(null);
  const [deleting, setDeleting] = useState<ReportInfo | null>(null);

  const load = useCallback(() => {
    api
      .reports()
      .then((r) => {
        setReports(r);
        setError(null);
      })
      .catch((e) => setError(explainError(e)));
  }, []);

  // reload when a recording starts or stops anywhere (the server list changes)
  useEffect(load, [load, refreshKey]);

  return (
    <section className="card" aria-label="Test reports">
      <div className="card-head">
        <div>
          <h2>Test reports</h2>
          <p className="card-note">
            Start a recording with <strong>Record test…</strong> on the Traffic Profile or Telemetry
            page. The GUI server samples every second until you stop it, then renders a PDF: setup,
            LLDP/CDP neighbors, traffic actions, loss and convergence per direction, latency, errors
            and events. Reports are kept for everyone using this GUI.
          </p>
        </div>
        <button type="button" onClick={load}>
          Refresh
        </button>
      </div>
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
      {reports === null ? (
        <p className="muted">Loading…</p>
      ) : reports.length === 0 ? (
        <p className="muted">No reports yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="num" aria-label="Reports">
            <thead>
              <tr>
                <th>Test</th>
                <th>Server</th>
                <th>Started</th>
                <th>Duration</th>
                <th>Lost packets</th>
                <th>Outages</th>
                <th>Longest convergence</th>
                <th>Max latency</th>
                <th>Errors</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {reports.map((r) => (
                <tr key={r.id} data-testid={`report-${r.title}`}>
                  <td>
                    <strong>{r.title}</strong>
                    {r.note && <div className="muted small">{r.note}</div>}
                  </td>
                  <td>
                    {r.server_name}
                    {r.mode && <span className="muted small"> · {r.mode}</span>}
                  </td>
                  <td>{new Date(r.started_at * 1000).toLocaleString()}</td>
                  <td>{elapsed(r.duration_s)}</td>
                  <td className={r.total_lost ? "bad-text" : undefined}>
                    {r.total_lost.toLocaleString("en-US")}
                  </td>
                  <td>{r.outages}</td>
                  <td>{fmtMs(r.longest_convergence_ms)}</td>
                  <td>{fmtUs(r.max_latency_us)}</td>
                  <td className={r.total_errors ? "bad-text" : undefined}>{r.total_errors}</td>
                  <td className="row end">
                    <a
                      className="button-link primary"
                      href={api.reportPdfUrl(r.id)}
                      aria-label={`Download PDF ${r.title}`}
                    >
                      PDF
                    </a>
                    <button
                      type="button"
                      className="danger-outline"
                      aria-label={`Delete report ${r.title}`}
                      onClick={() => setDeleting(r)}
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
      {deleting && (
        <ConfirmDialog
          title={`Delete report "${deleting.title}"?`}
          confirmLabel="Delete"
          onCancel={() => setDeleting(null)}
          onConfirm={async () => {
            const r = deleting;
            setDeleting(null);
            try {
              await api.deleteReport(r.id);
            } catch (e) {
              setError(explainError(e));
            }
            load();
          }}
        >
          <p>The PDF and its recorded data are removed from the GUI server for everyone.</p>
        </ConfirmDialog>
      )}
    </section>
  );
}
