// Server list as a file (#35): export as YAML or JSON, import either (merged by name: entries
// with the same name are updated, new ones added, none deleted).
import { useRef, useState } from "react";

import { api } from "../api/client";
import type { ImportResult } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { ErrorBanner } from "./ErrorBanner";

export function importSummary(r: ImportResult): string {
  const part = (n: number, what: string) => `${n} ${what}`;
  const names = [...r.added, ...r.updated];
  return (
    `Imported: ${part(r.added.length, "added")}, ${part(r.updated.length, "updated")}` +
    (names.length ? ` (${names.join(", ")})` : "")
  );
}

export function ServerListFile({ onChanged }: { onChanged: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<Explained | null>(null);

  async function importFile(file: File) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(importSummary(await api.importServers(file)));
      onChanged();
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = ""; // the same file can be picked again
    }
  }

  return (
    <div className="server-list-file" role="group" aria-label="Server list file">
      <a className="button-link" href={api.serversExportUrl("yaml")} download>
        Export YAML
      </a>
      <a className="button-link" href={api.serversExportUrl("json")} download>
        Export JSON
      </a>
      <button type="button" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? "Importing…" : "Import…"}
      </button>
      <input
        ref={input}
        type="file"
        hidden
        aria-label="Server list file to import"
        accept=".yaml,.yml,.json,application/json,application/yaml,text/yaml"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void importFile(f);
        }}
      />
      {result && (
        <span className="muted small" role="status">
          {result}
        </span>
      )}
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </div>
  );
}
