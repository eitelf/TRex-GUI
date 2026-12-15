// Time reference (#39): NTP server or PTP (host clock via linuxptp) for the whole GUI, so
// times in logs and reports can be matched with the logs of switches and DUTs.
import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { DhcpNtpServer, TimeRefInfo, TimeRefSettings } from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import { timeRefText } from "../lib/timeRef";
import { ErrorBanner } from "./ErrorBanner";

export function TimeRefCard({
  info,
  onChanged,
}: {
  info: TimeRefInfo | null;
  onChanged: () => void;
}) {
  // the user's edits; null = show what is saved
  const [draft, setForm] = useState<TimeRefSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Explained | null>(null);
  // NTP servers from DHCP (#49): the GUI host's and the TRex hosts' leases
  const [dhcpNtp, setDhcpNtp] = useState<DhcpNtpServer[] | null>(null);

  useEffect(() => {
    let live = true;
    api.timeRefDhcpNtp().then(
      (list) => live && setDhcpNtp(list ?? []),
      () => live && setDhcpNtp([]),
    );
    return () => {
      live = false;
    };
  }, []);

  if (!info) return null;
  const form = draft ?? info.settings;
  const st = info.status;
  const dirty = JSON.stringify(form) !== JSON.stringify(info.settings);

  async function call(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <section className="card" aria-label="Time reference">
      <div className="card-head">
        <h2>Time reference</h2>
        {info.settings.source !== "none" && (
          <span
            className={`pill ${st?.ok ? "ok" : "warn"}`}
            data-testid="timeref-status"
            title={st ? `checked ${new Date(st.checked_at * 1000).toLocaleTimeString()}` : ""}
          >
            {st?.ok ? "✔" : "▲"} {timeRefText(st)}
          </span>
        )}
      </div>
      <p className="muted small">
        Logs and test reports use the GUI server's clock. Set a reference so their times can be
        matched with the logs of switches and DUTs: an <strong>NTP</strong> server (the GUI
        measures its clock offset every minute and corrects the times), or <strong>PTP</strong>{" "}
        (this host's clock follows PTP with linuxptp; the GUI reads ptp4l's state).
      </p>
      <form
        className="row wrap"
        aria-label="Time reference settings"
        onSubmit={(e) => {
          e.preventDefault();
          void call(async () => {
            await api.setTimeRef(form);
            setForm(null);
          });
        }}
      >
        <label>
          Source
          <select
            value={form.source}
            onChange={(e) =>
              setForm({ ...form, source: e.target.value as TimeRefSettings["source"] })
            }
          >
            <option value="none">None (GUI server clock)</option>
            <option value="ntp">NTP server</option>
            <option value="ptp">PTP (linuxptp on this host)</option>
          </select>
        </label>
        {form.source === "ntp" && (
          <label>
            NTP server
            <input
              value={form.ntp_server ?? ""}
              placeholder="e.g. ntp.lab or 10.0.0.1:123"
              maxLength={260}
              required
              onChange={(e) => setForm({ ...form, ntp_server: e.target.value })}
            />
          </label>
        )}
        {form.source === "ptp" && (
          <>
            <label>
              ptp4l socket
              <input
                value={form.ptp_socket}
                maxLength={200}
                onChange={(e) => setForm({ ...form, ptp_socket: e.target.value })}
              />
            </label>
            <label>
              Domain
              <input
                type="number"
                min={0}
                max={255}
                value={form.ptp_domain}
                onChange={(e) => setForm({ ...form, ptp_domain: Number(e.target.value) })}
              />
            </label>
          </>
        )}
        <button type="submit" className="primary" disabled={busy || !dirty}>
          {busy ? "Checking…" : "Save and check"}
        </button>
        {info.settings.source !== "none" && (
          <button type="button" disabled={busy} onClick={() => void call(api.checkTimeRef)}>
            Check now
          </button>
        )}
      </form>
      <DhcpNtpChoices
        list={dhcpNtp}
        current={form.source === "ntp" ? form.ntp_server : null}
        onPick={(address) => setForm({ ...form, source: "ntp", ntp_server: address })}
      />
      {error && <ErrorBanner error={error} onClose={() => setError(null)} />}
    </section>
  );
}

/** #49: NTP servers that DHCP gave to the hosts, as choices for the NTP reference. */
function DhcpNtpChoices({
  list,
  current,
  onPick,
}: {
  list: DhcpNtpServer[] | null;
  current: string | null;
  onPick: (address: string) => void;
}) {
  if (list === null) return null;
  const by = new Map<string, string[]>();
  for (const n of list) by.set(n.address, [...(by.get(n.address) ?? []), `${n.host}, ${n.interface}`]);
  return (
    <div className="row wrap" role="group" aria-label="NTP servers from DHCP">
      <span className="muted small">NTP servers from DHCP:</span>
      {by.size === 0 ? (
        <span className="muted small" data-testid="dhcp-ntp-none">
          none. The DHCP servers send no NTP server (option 42), or the helper trex-host-netinfo
          is not installed on the hosts.
        </span>
      ) : (
        [...by].map(([address, from]) => (
          <button
            key={address}
            type="button"
            disabled={current === address}
            title={`From DHCP: ${from.join("; ")}`}
            onClick={() => onPick(address)}
          >
            {current === address ? `${address} (selected)` : `Use ${address}`}{" "}
            <span className="muted small">({from.join("; ")})</span>
          </button>
        ))
      )}
    </div>
  );
}
