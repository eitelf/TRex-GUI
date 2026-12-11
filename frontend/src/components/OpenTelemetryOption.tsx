import { useOpenTelemetry } from "../lib/prefs";

/** #44: one option for all traffic cards: after Start, go to the Telemetry page. */
export function OpenTelemetryOption() {
  const [on, setOn] = useOpenTelemetry();
  return (
    <label className="check" title="After Start, show the Telemetry page of this traffic">
      <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} />
      Open Telemetry after start
    </label>
  );
}
