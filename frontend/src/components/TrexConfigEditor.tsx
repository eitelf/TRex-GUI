// TRex platform config for one server (#41): a guided setup when the host has no config, and
// the same editor to change, import and export it later. Each setting is explained (HELP).
// The bridge checks the config and makes the YAML; it pushes the file to the host at start.
import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import type {
  HostTrexConfig,
  NicInfo,
  ServerState,
  TrexConfigCheck,
  TrexMode,
} from "../api/types";
import { explainError, type Explained } from "../lib/errors";
import {
  HELP,
  draftProblems,
  emptyPort,
  fitDualIf,
  fromDraft,
  guidedDraft,
  loopbackAddresses,
  nicFor,
  shortPci,
  toDraft,
  type AddrMode,
  type ConfigDraft,
  type IfaceKind,
  type PortDraft,
} from "../lib/trexConfig";
import { ErrorBanner } from "./ErrorBanner";

export const STEPS = ["Source", "Interfaces", "Addresses", "CPU", "More", "Review"] as const;
type Step = (typeof STEPS)[number];

interface Props {
  server: ServerState;
  /** opened because a start failed: the host has no config */
  missing?: boolean;
  onClose: () => void;
  /** after Save; with `start`, the caller starts TRex in that mode */
  /** start: start TRex in this mode; restart: TRex runs, restart it to apply (#51) */
  onSaved: (start?: TrexMode, restart?: boolean) => void;
}

function Help({ children }: { children: string }) {
  return <p className="help">{children}</p>;
}

function nicLabel(n: NicInfo): string {
  const name = [n.vendor, n.device].filter(Boolean).join(" ");
  return `${shortPci(n.pci)}${n.interface ? ` · ${n.interface}` : ""}${name ? ` · ${name}` : ""}`;
}

function download(name: string, text: string) {
  if (typeof URL.createObjectURL !== "function") return; // tests (jsdom)
  const url = URL.createObjectURL(new Blob([text], { type: "application/yaml" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const KINDS: { kind: IfaceKind; label: string }[] = [
  { kind: "pci", label: "NIC (DPDK)" },
  { kind: "linux", label: "Linux interface (af_packet)" },
  { kind: "dummy", label: "Dummy" },
  { kind: "custom", label: "Custom" },
];

const ADDR: { mode: AddrMode; label: string }[] = [
  { mode: "ip", label: "IP + gateway" },
  { mode: "mac", label: "MAC addresses" },
  { mode: "none", label: "TRex default" },
];

export function TrexConfigEditor({ server, missing = false, onClose, onSaved }: Props) {
  const saved = server.daemon?.trex_config ?? null;
  const entry = { rpc: server.sync_port, pub: server.async_port };
  const [step, setStep] = useState<Step>(saved ? "Review" : "Source");
  const [draft, setDraft] = useState<ConfigDraft | null>(saved ? toDraft(saved) : null);
  const [nics, setNics] = useState<NicInfo[] | null>(null);
  const [nicError, setNicError] = useState<string | null>(null);
  const [host, setHost] = useState<HostTrexConfig | null>(null);
  // the bridge's check of one config (by its JSON); stale results are not shown
  const [checkOf, setCheckOf] = useState<{ key: string; result: TrexConfigCheck } | null>(null);
  const [yamlText, setYamlText] = useState<string | null>(null); // YAML edit mode
  const [error, setError] = useState<Explained | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const srv = api.server(server.id);

  // what the host has: its NICs and its own config file
  useEffect(() => {
    let live = true;
    srv
      .nics()
      .then((n) => live && setNics(n))
      .catch((e: unknown) => {
        if (!live) return;
        setNics([]);
        setNicError(explainError(e).detail);
      });
    srv
      .hostConfig()
      .then((h) => live && setHost(h))
      .catch(() => live && setHost(null));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per opened server
  }, [server.id]);

  const config = draft ? fromDraft(draft, entry) : null;
  const configKey = JSON.stringify(config);
  const checked = checkOf?.key === configKey ? checkOf.result : null;
  // the review shows what the bridge makes of the config
  useEffect(() => {
    if (step !== "Review" || !config) return;
    let live = true;
    api
      .checkTrexConfig(config)
      .then((c) => {
        if (!live) return;
        setCheckOf({ key: configKey, result: c });
        setError(null);
      })
      .catch((e: unknown) => live && setError(explainError(e)));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- configKey stands for config
  }, [step, configKey]);

  const problems = draft ? draftProblems(draft, nics ?? []) : [];
  const blocking = problems.some((p) => p.level === "error");
  const update = (fn: (d: ConfigDraft) => ConfigDraft) => setDraft((d) => (d ? fn(d) : d));
  const setPort = (i: number, change: Partial<PortDraft>) =>
    update((d) => ({ ...d, ports: d.ports.map((p, k) => (k === i ? { ...p, ...change } : p)) }));

  function startFrom(cfg: ConfigDraft, to: Step) {
    setDraft(cfg);
    setError(null);
    setYamlText(null);
    setStep(to);
  }

  async function importFile(f: File) {
    setBusy(true);
    setError(null);
    try {
      startFrom(toDraft((await api.parseTrexConfig(f)).config), "Review");
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
      if (file.current) file.current.value = "";
    }
  }

  async function applyYaml() {
    if (yamlText === null) return;
    setBusy(true);
    try {
      const c = await api.parseTrexConfig(new Blob([yamlText], { type: "application/yaml" }));
      startFrom(toDraft(c.config), "Review");
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
    }
  }

  async function save(start?: TrexMode, restart = false) {
    if (!checked) return;
    setBusy(true);
    setError(null);
    try {
      await srv.setTrexConfig(checked.config);
      onSaved(start, restart);
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await srv.setTrexConfig(null);
      onSaved();
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(false);
    }
  }

  const idx = STEPS.indexOf(step);
  const go = (s: Step) => {
    setError(null);
    if (s === "CPU" && draft && !draft.platformAuto)
      update((d) => ({ ...d, dualIf: fitDualIf(d, nics ?? []) }));
    setStep(s);
  };
  const modes: TrexMode[] = server.daemon?.mode === "STL" ? ["STL", "ASTF"] : ["ASTF", "STL"];

  return (
    <div className="overlay">
      <div
        className="dialog dialog-wide trex-config"
        role="dialog"
        aria-modal="true"
        aria-label={`TRex config ${server.name}`}
      >
        <div className="card-head">
          <h3>TRex config · {server.name}</h3>
          <span className="muted small">
            {saved ? "kept in the GUI, sent to the host at each start" : "not set up in the GUI"}
          </span>
        </div>
        {missing && (
          <div className="banner" role="status">
            <div>
              <strong>TRex did not start: the host has no TRex config.</strong>
              <p className="hint">Make a config here. The GUI then uses it for every start.</p>
            </div>
          </div>
        )}

        <nav className="steps" aria-label="Steps">
          {STEPS.map((s, i) => (
            <button
              key={s}
              type="button"
              className="step"
              aria-current={s === step ? "step" : undefined}
              disabled={busy || (s !== "Source" && !draft)}
              onClick={() => go(s)}
            >
              <span className="step-no">{i + 1}</span> {s}
            </button>
          ))}
        </nav>

        <div className="step-body">
          {step === "Source" && (
            <section aria-label="Source">
              <Help>{HELP.intro}</Help>
              <div className="choices">
                <div className="choice">
                  <button
                    type="button"
                    className="primary"
                    disabled={busy || nics === null}
                    onClick={() => startFrom(guidedDraft(nics ?? []), "Interfaces")}
                  >
                    {nics === null ? "Reading the host's NICs…" : "Guided setup"}
                  </button>
                  <Help>{HELP.sourceGuided}</Help>
                </div>
                <div className="choice">
                  <button
                    type="button"
                    disabled={busy || !host?.config}
                    onClick={() => host?.config && startFrom(toDraft(host.config), "Review")}
                  >
                    Load from the host
                  </button>
                  <Help>{HELP.sourceHost}</Help>
                  {host && !host.present && (
                    <p className="muted small">The host has no config file.</p>
                  )}
                  {host?.present && !host.config && (
                    <p className="warn-text small">
                      The file on the host cannot be read by the GUI: {host.error}
                    </p>
                  )}
                </div>
                <div className="choice">
                  <button type="button" disabled={busy} onClick={() => file.current?.click()}>
                    Import file…
                  </button>
                  <Help>{HELP.sourceFile}</Help>
                  <input
                    ref={file}
                    type="file"
                    hidden
                    aria-label="TRex config file to import"
                    accept=".yaml,.yml,application/yaml,text/yaml"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void importFile(f);
                    }}
                  />
                </div>
                {saved && (
                  <div className="choice">
                    {confirmRemove ? (
                      <div className="row">
                        <button
                          type="button"
                          className="danger-outline"
                          disabled={busy}
                          onClick={() => void remove()}
                        >
                          Yes, remove it
                        </button>
                        <button type="button" onClick={() => setConfirmRemove(false)}>
                          Keep it
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="danger-outline"
                        onClick={() => setConfirmRemove(true)}
                      >
                        Remove GUI config
                      </button>
                    )}
                    <Help>{HELP.sourceRemove}</Help>
                  </div>
                )}
              </div>
            </section>
          )}

          {step === "Interfaces" && draft && (
            <section aria-label="Interfaces">
              <Help>{HELP.interfaces}</Help>
              <div className="config-scroll">
<table className="config-table" aria-label="TRex ports">
                <thead>
                  <tr>
                    <th>Port</th>
                    <th>Type</th>
                    <th>Interface</th>
                    <th>
                      <span className="sr-only">Order</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {draft.ports.map((p, i) => {
                    const nic = nicFor(p, nics ?? []);
                    return (
                      <tr key={i}>
                        <td className="mono">{i}</td>
                        <td>
                          <select
                            aria-label={`Port ${i} type`}
                            value={p.kind}
                            onChange={(e) => {
                              const kind = e.target.value as IfaceKind;
                              setPort(i, { kind, value: kind === "dummy" ? "" : p.value });
                            }}
                          >
                            {KINDS.map((k) => (
                              <option key={k.kind} value={k.kind}>
                                {k.label}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          {p.kind === "dummy" ? (
                            <span className="muted">no card</span>
                          ) : (
                            <input
                              aria-label={`Port ${i} interface`}
                              list={p.kind === "pci" ? "nic-pci" : p.kind === "linux" ? "nic-if" : undefined}
                              value={p.value}
                              spellCheck={false}
                              placeholder={
                                p.kind === "pci"
                                  ? "PCI address, e.g. 03:00.0"
                                  : p.kind === "linux"
                                    ? "Linux interface, e.g. eth1"
                                    : "--vdev=..."
                              }
                              onChange={(e) => setPort(i, { value: e.target.value })}
                            />
                          )}
                          {nic && (
                            <span className={nic.active ? "warn-text small" : "muted small"}>
                              {" "}
                              {nic.driver}
                              {nic.numa != null && ` · NUMA ${nic.numa}`}
                              {nic.active && " · in use by Linux"}
                            </span>
                          )}
                        </td>
                        <td className="row end">
                          <button
                            type="button"
                            aria-label={`Move port ${i} up`}
                            disabled={i === 0}
                            onClick={() =>
                              update((d) => {
                                const ports = [...d.ports];
                                [ports[i - 1], ports[i]] = [ports[i], ports[i - 1]];
                                return { ...d, ports };
                              })
                            }
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            aria-label={`Remove port ${i}`}
                            onClick={() =>
                              update((d) => ({ ...d, ports: d.ports.filter((_, k) => k !== i) }))
                            }
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
</div>
              <datalist id="nic-pci">
                {(nics ?? []).map((n) => (
                  <option key={n.pci} value={shortPci(n.pci)}>
                    {nicLabel(n)}
                  </option>
                ))}
              </datalist>
              <datalist id="nic-if">
                {(nics ?? [])
                  .filter((n) => n.interface)
                  .map((n) => (
                    <option key={n.pci} value={n.interface!}>
                      {nicLabel(n)}
                    </option>
                  ))}
              </datalist>
              <div className="row">
                <button
                  type="button"
                  onClick={() =>
                    update((d) => ({ ...d, ports: [...d.ports, emptyPort("pci")] }))
                  }
                >
                  Add port
                </button>
                <button
                  type="button"
                  onClick={() =>
                    update((d) => ({ ...d, ports: [...d.ports, emptyPort("dummy")] }))
                  }
                >
                  Add dummy port
                </button>
              </div>
              <ul className="help-list">
                <li>{HELP.kindPci}</li>
                <li>{HELP.kindLinux}</li>
                <li>{HELP.kindDummy}</li>
                <li>{HELP.kindCustom}</li>
              </ul>
              <h4>Network cards of the host</h4>
              {nicError && <p className="warn-text small">Cannot read the NICs: {nicError}</p>}
              {nics && nics.length > 0 && (
                <div className="config-scroll">
<table className="config-table" aria-label="Host NICs">
                  <thead>
                    <tr>
                      <th>PCI</th>
                      <th>Linux name</th>
                      <th>Driver</th>
                      <th>Card</th>
                      <th>NUMA</th>
                      <th>MAC</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {nics.map((n) => (
                      <tr key={n.pci}>
                        <td className="mono">{shortPci(n.pci)}</td>
                        <td className="mono">{n.interface ?? "—"}</td>
                        <td>{n.driver ?? "—"}</td>
                        <td>{[n.vendor, n.device].filter(Boolean).join(" ") || "—"}</td>
                        <td>{n.numa ?? "—"}</td>
                        <td className="mono">{n.mac ?? "—"}</td>
                        <td>
                          {n.active ? (
                            <span className="warn-text" title={HELP.activeNic}>
                              In use by Linux
                            </span>
                          ) : n.dpdk_bound ? (
                            "Bound to DPDK"
                          ) : n.dpdk_supported ? (
                            "Free · DPDK"
                          ) : (
                            <span title={HELP.kindLinux}>Free · use Linux interface</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
</div>
              )}
              <p className="muted small">
                Virtual interfaces (veth, bridges) are not in this list. Type their name with the
                type “Linux interface”.
              </p>
            </section>
          )}

          {step === "Addresses" && draft && (
            <section aria-label="Addresses">
              <Help>{HELP.addresses}</Help>
              <div className="row">
                <button
                  type="button"
                  onClick={() => update((d) => ({ ...d, ports: loopbackAddresses(d.ports) }))}
                >
                  Fill loopback addresses
                </button>
              </div>
              <Help>{HELP.loopback}</Help>
              <div className="config-scroll">
<table className="config-table" aria-label="Port addresses">
                <thead>
                  <tr>
                    <th>Port</th>
                    <th>Addressing</th>
                    <th>Values</th>
                  </tr>
                </thead>
                <tbody>
                  {draft.ports.map((p, i) => (
                    <tr key={i}>
                      <td className="mono">{i}</td>
                      <td>
                        <select
                          aria-label={`Port ${i} addressing`}
                          value={p.addr}
                          onChange={(e) => setPort(i, { addr: e.target.value as AddrMode })}
                        >
                          {ADDR.map((a) => (
                            <option key={a.mode} value={a.mode}>
                              {a.label}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="row">
                        {p.addr === "ip" && (
                          <>
                            <input
                              aria-label={`Port ${i} IP`}
                              placeholder="IP, e.g. 1.1.1.1"
                              value={p.ip}
                              onChange={(e) => setPort(i, { ip: e.target.value })}
                            />
                            <input
                              aria-label={`Port ${i} gateway`}
                              placeholder="gateway"
                              value={p.gw}
                              onChange={(e) => setPort(i, { gw: e.target.value })}
                            />
                          </>
                        )}
                        {p.addr === "mac" && (
                          <>
                            <input
                              aria-label={`Port ${i} destination MAC`}
                              placeholder="destination MAC"
                              value={p.dest_mac}
                              onChange={(e) => setPort(i, { dest_mac: e.target.value })}
                            />
                            <input
                              aria-label={`Port ${i} source MAC`}
                              placeholder="source MAC (optional)"
                              value={p.src_mac}
                              onChange={(e) => setPort(i, { src_mac: e.target.value })}
                            />
                          </>
                        )}
                        {p.addr === "none" && <span className="muted">—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
</div>
              <ul className="help-list">
                <li>{HELP.addrIp}</li>
                <li>{HELP.addrMac}</li>
                <li>{HELP.addrNone}</li>
              </ul>
            </section>
          )}

          {step === "CPU" && draft && (
            <section aria-label="CPU">
              <div className="form-grid">
                <label>
                  Cores per port pair (c)
                  <input
                    type="number"
                    min={1}
                    max={64}
                    value={draft.c ?? ""}
                    placeholder="TRex default"
                    onChange={(e) =>
                      update((d) => ({
                        ...d,
                        c: e.target.value === "" ? null : Number(e.target.value),
                      }))
                    }
                  />
                </label>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={draft.low_end}
                    onChange={(e) => update((d) => ({ ...d, low_end: e.target.checked }))}
                  />
                  Low end (one core, less memory)
                </label>
              </div>
              <Help>{HELP.cores}</Help>
              <Help>{HELP.lowEnd}</Help>
              <fieldset className="group">
                <legend>Core selection</legend>
                <label className="check">
                  <input
                    type="radio"
                    name="platform"
                    checked={draft.platformAuto}
                    onChange={() => update((d) => ({ ...d, platformAuto: true }))}
                  />
                  TRex selects the cores
                </label>
                <label className="check">
                  <input
                    type="radio"
                    name="platform"
                    checked={!draft.platformAuto}
                    onChange={() =>
                      update((d) => {
                        const next = { ...d, platformAuto: false };
                        return { ...next, dualIf: fitDualIf(next, nics ?? []) };
                      })
                    }
                  />
                  Select the cores manually
                </label>
                <Help>{HELP.platform}</Help>
                {!draft.platformAuto && (
                  <>
                    <div className="form-grid">
                      <label>
                        Master thread
                        <input
                          type="number"
                          min={0}
                          value={draft.master}
                          onChange={(e) => update((d) => ({ ...d, master: Number(e.target.value) }))}
                        />
                      </label>
                      <label>
                        Latency thread
                        <input
                          type="number"
                          min={0}
                          value={draft.latency}
                          onChange={(e) =>
                            update((d) => ({ ...d, latency: Number(e.target.value) }))
                          }
                        />
                      </label>
                    </div>
                    <Help>{`${HELP.master} ${HELP.latency}`}</Help>
                    {draft.dualIf.map((x, k) => (
                      <div className="form-grid" key={k}>
                        <label>
                          {`Ports ${2 * k}+${2 * k + 1}: socket`}
                          <input
                            type="number"
                            min={0}
                            max={7}
                            value={x.socket}
                            onChange={(e) =>
                              update((d) => ({
                                ...d,
                                dualIf: d.dualIf.map((r, j) =>
                                  j === k ? { ...r, socket: Number(e.target.value) } : r,
                                ),
                              }))
                            }
                          />
                        </label>
                        <label className="span-2">
                          {`Ports ${2 * k}+${2 * k + 1}: threads`}
                          <input
                            value={x.threads}
                            placeholder="e.g. 2,3"
                            onChange={(e) =>
                              update((d) => ({
                                ...d,
                                dualIf: d.dualIf.map((r, j) =>
                                  j === k ? { ...r, threads: e.target.value } : r,
                                ),
                              }))
                            }
                          />
                        </label>
                      </div>
                    ))}
                    <Help>{HELP.dualIf}</Help>
                  </>
                )}
              </fieldset>
            </section>
          )}

          {step === "More" && draft && (
            <section aria-label="More">
              <div className="form-grid">
                <label>
                  Prefix
                  <input
                    value={draft.prefix}
                    placeholder="none"
                    onChange={(e) => update((d) => ({ ...d, prefix: e.target.value }))}
                  />
                </label>
                <label>
                  Memory limit (MB)
                  <input
                    type="number"
                    min={256}
                    value={draft.limit_memory ?? ""}
                    placeholder="TRex default"
                    onChange={(e) =>
                      update((d) => ({
                        ...d,
                        limit_memory: e.target.value === "" ? null : Number(e.target.value),
                      }))
                    }
                  />
                </label>
                <label>
                  Port bandwidth (Gb/s)
                  <input
                    type="number"
                    min={1}
                    value={draft.port_bandwidth_gb ?? ""}
                    placeholder="link speed"
                    onChange={(e) =>
                      update((d) => ({
                        ...d,
                        port_bandwidth_gb: e.target.value === "" ? null : Number(e.target.value),
                      }))
                    }
                  />
                </label>
                <label>
                  RPC / async port
                  <input readOnly value={`${entry.rpc} / ${entry.pub}`} />
                </label>
              </div>
              <ul className="help-list">
                <li>{HELP.prefix}</li>
                <li>{HELP.limitMemory}</li>
                <li>{HELP.bandwidth}</li>
                <li>{HELP.zmq}</li>
              </ul>
              {Object.keys(draft.extra).length > 0 && (
                <p className="muted small">
                  {HELP.extra} ({Object.keys(draft.extra).join(", ")})
                </p>
              )}
            </section>
          )}

          {step === "Review" && draft && (
            <section aria-label="Review">
              <Help>{HELP.review}</Help>
              {yamlText === null ? (
                <pre className="log-text" aria-label="TRex config YAML" tabIndex={0}>
                  {checked?.yaml ?? (error ? "" : "Checking…")}
                </pre>
              ) : (
                <textarea
                  className="yaml-edit"
                  aria-label="Edit TRex config YAML"
                  spellCheck={false}
                  value={yamlText}
                  onChange={(e) => setYamlText(e.target.value)}
                />
              )}
              <div className="row">
                {yamlText === null ? (
                  <>
                    <button
                      type="button"
                      disabled={!checked}
                      onClick={() => setYamlText(checked?.yaml ?? "")}
                    >
                      Edit YAML
                    </button>
                    <button
                      type="button"
                      disabled={!checked}
                      onClick={() => checked && download("trex_cfg.yaml", checked.yaml)}
                    >
                      Export file
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" disabled={busy} onClick={() => void applyYaml()}>
                      Apply YAML
                    </button>
                    <button type="button" onClick={() => setYamlText(null)}>
                      Discard YAML changes
                    </button>
                  </>
                )}
              </div>
              {checked && checked.warnings.length > 0 && (
                <ul className="problems" aria-label="Warnings">
                  {checked.warnings.map((w) => (
                    <li key={w} className="warn-text">
                      {w}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {step !== "Source" && problems.length > 0 && (
            <ul className="problems" aria-label="Problems">
              {problems.map((p) => (
                <li key={p.text} className={p.level === "error" ? "error-text" : "warn-text"}>
                  {p.text}
                </li>
              ))}
            </ul>
          )}
        </div>

        {error && <ErrorBanner error={error} onClose={() => setError(null)} />}

        <div className="row end">
          <button type="button" onClick={onClose} disabled={busy}>
            Close
          </button>
          {idx > 0 && (
            <button type="button" disabled={busy} onClick={() => go(STEPS[idx - 1])}>
              Back
            </button>
          )}
          {step !== "Source" && step !== "Review" && (
            <button
              type="button"
              className="primary"
              disabled={busy || (step === "Interfaces" && blocking)}
              onClick={() => go(STEPS[idx + 1])}
            >
              Next
            </button>
          )}
          {step === "Review" && (
            <>
              <button
                type="button"
                className={missing ? undefined : "primary"}
                disabled={busy || !checked || yamlText !== null || blocking}
                onClick={() => void save()}
              >
                Save
              </button>
              {server.daemon_status?.reachable && !server.daemon_status.running && (
                <button
                  type="button"
                  className={missing ? "primary" : undefined}
                  disabled={busy || !checked || yamlText !== null || blocking}
                  onClick={() => void save(modes[0])}
                >
                  Save and start {modes[0]}
                </button>
              )}
              {server.daemon_status?.reachable && server.daemon_status.running && (
                <button
                  type="button"
                  disabled={busy || !checked || yamlText !== null || blocking}
                  title="TRex reads its config only at the start: save, then restart TRex (asks first)"
                  onClick={() => void save(undefined, true)}
                >
                  Save and restart {server.daemon_status.mode ?? modes[0]}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
