// #48: which profile (with which tunables) the form loaded last. It stays until the unload.
import { describeTunables, type LoadedProfile } from "../lib/trafficForm";

interface Props {
  loaded: LoadedProfile | null;
  /** false: the ports have no streams any more (for example TRex was restarted) */
  onTrex: boolean;
  testId: string;
}

export function LoadedProfileNote({ loaded, onTrex, testId }: Props) {
  if (!loaded) return null;
  const tunables = describeTunables(loaded.tunables);
  return (
    <p className="card-note loaded-profile" data-testid={testId}>
      Loaded: <code>{loaded.path}</code>
      {tunables !== "" && <> · tunables {tunables}</>}
      {!onTrex && (
        <span className="error-text">
          {" "}
          · not on TRex now (for example after a TRex restart): click Load profile again
        </span>
      )}
    </p>
  );
}
