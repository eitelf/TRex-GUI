import type { Explained } from "../lib/errors";

export function ErrorBanner({ error, onClose }: { error: Explained; onClose?: () => void }) {
  return (
    <div className="banner banner-error" role="alert">
      <div>
        <strong>{error.title}</strong>
        {error.hint && <p className="hint">{error.hint}</p>}
        {error.detail && <code className="detail">{error.detail}</code>}
      </div>
      {onClose && (
        <button type="button" className="icon-btn" aria-label="Dismiss" onClick={onClose}>
          ×
        </button>
      )}
    </div>
  );
}
