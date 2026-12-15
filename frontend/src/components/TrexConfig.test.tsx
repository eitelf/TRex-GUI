// Issue #41: a guided TRex platform config (trex_cfg.yaml) when the host has none; change,
// import and export it later; every setting explained.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { DaemonSettings, TrexConfig } from "../api/types";
import {
  HELP,
  draftProblems,
  fitDualIf,
  fromDraft,
  guidedDraft,
  toDraft,
  type ConfigDraft,
} from "../lib/trexConfig";
import { NICS, daemonStatus, installFakeBridge, serverState } from "../test/fakeBridge";
import { configText } from "./ServerDatabase";
import { DEFAULT_DAEMON } from "./ServerForm";

const DAEMON: DaemonSettings = { ...DEFAULT_DAEMON };
const ENTRY = { rpc: 4501, pub: 4500 };
const LOOPBACK: TrexConfig = {
  version: 2,
  interfaces: ["--vdev=net_af_packet0,iface=trex0", "--vdev=net_af_packet1,iface=trex1"],
  c: 1,
  port_info: [
    { ip: "1.1.1.1", default_gw: "2.2.2.2" },
    { ip: "2.2.2.2", default_gw: "1.1.1.1" },
  ],
};

describe("TRex config draft (#41)", () => {
  it("round trip keeps every key, also the unknown ones", () => {
    const cfg: TrexConfig = {
      ...LOOPBACK,
      rx_desc: 1024,
      port_info: [{ ip: "1.1.1.1", default_gw: "2.2.2.2", vlan: 10 }, { dest_mac: "00:11:22:33:44:55" }],
      platform: { master_thread_id: 0, latency_thread_id: 1, dual_if: [{ socket: 0, threads: [2, 3] }] },
    };
    const d = toDraft(cfg);
    expect(d.ports.map((p) => [p.kind, p.value, p.addr])).toEqual([
      ["linux", "trex0", "ip"],
      ["linux", "trex1", "mac"],
    ]);
    expect(fromDraft(d, ENTRY)).toEqual(cfg);
    // the server entry's ports go into the config when they are not TRex's defaults
    expect(fromDraft(d, { rpc: 14501, pub: 14500 })).toMatchObject({
      zmq_rpc_port: 14501,
      zmq_pub_port: 14500,
    });
  });

  it("guided draft: free NICs only, af_packet where DPDK is not known, even count", () => {
    const d = guidedDraft(NICS);
    expect(fromDraft(d, ENTRY).interfaces).toEqual([
      "03:00.0",
      "03:00.1",
      "--vdev=net_af_packet0,iface=enp130s0f0", // qlcnic: no DPDK driver known
      "dummy", // 3 free NICs: one dummy makes the count even
    ]);
    expect(d.ports.map((p) => [p.addr, p.ip, p.gw])).toEqual([
      ["ip", "1.1.1.1", "2.2.2.2"],
      ["ip", "2.2.2.2", "1.1.1.1"],
      ["none", "", ""], // its partner is a dummy: no loopback peer, the user sets the DUT
      ["none", "", ""],
    ]);
    // no NICs known (e.g. only veth): two Linux ports to fill in
    expect(guidedDraft([]).ports.map((p) => p.kind)).toEqual(["linux", "linux"]);
  });

  it("problems: odd count, duplicates, the management NIC, NUMA, missing values", () => {
    const base = guidedDraft(NICS);
    const d: ConfigDraft = {
      ...base,
      ports: [
        { ...base.ports[0], value: "01:00.0" }, // management NIC, NUMA 0
        { ...base.ports[1], kind: "pci", value: "82:00.0", addr: "ip", gw: "" }, // NUMA 1
        { ...base.ports[1], value: "01:00.0" },
      ],
    };
    const texts = draftProblems(d, NICS).map((p) => `${p.level}: ${p.text}`);
    expect(texts).toEqual(
      expect.arrayContaining([
        expect.stringMatching(/^error: TRex needs an even number of ports \(3/),
        expect.stringMatching(/^error: Port 2: 01:00.0 is also port 0/),
        expect.stringMatching(/^warning: Port 0: eno1 is in use by Linux/),
        expect.stringMatching(/^warning: Port 1: DPDK may not support the driver qlcnic/),
        expect.stringMatching(/^warning: Ports 0 and 1 are on different CPU sockets/),
        expect.stringMatching(/^error: Port 1: type the IP address and the gateway/),
      ]),
    );
    expect(draftProblems(guidedDraft(NICS), NICS).filter((p) => p.level === "error")).toEqual([]);
  });

  it("manual cores: one row per port pair, threads after master and latency", () => {
    const d = { ...guidedDraft(NICS), platformAuto: false, c: 2 };
    expect(fitDualIf(d, NICS)).toEqual([
      { socket: 0, threads: "2,3" },
      { socket: 1, threads: "4,5" }, // the pair's first NIC is on NUMA 1
    ]);
  });

  it("state text in the server list", () => {
    const st = daemonStatus({ config: "missing" });
    expect(configText({ daemon: DAEMON, daemon_status: st })).toBe("No TRex config");
    expect(
      configText({ daemon: { ...DAEMON, trex_config: LOOPBACK }, daemon_status: st }),
    ).toBe("Config: GUI");
    expect(configText({ daemon: DAEMON, daemon_status: daemonStatus() })).toBe("Config: host file");
    expect(configText({ daemon: null, daemon_status: null })).toBeNull();
  });
});

async function renderWith(over: Parameters<typeof serverState>[0] = {}) {
  window.location.hash = "#/server";
  const bridge = installFakeBridge({
    servers: [
      serverState({ daemon: DAEMON, daemon_status: daemonStatus({ config: "missing" }), ...over }),
    ],
  });
  render(<App />);
  const row = within(await screen.findByTestId("server-Lab A"));
  return { bridge, row };
}

describe("TRex config editor (#41)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("guided setup from the host's NICs, review, save; every step is explained", async () => {
    const { bridge, row } = await renderWith();
    expect(row.getByTestId("trex-config-Lab A")).toHaveTextContent("No TRex config");
    // the state keeps its own exact text; the config line is separate (e2e reads the state)
    expect(row.getByTestId("trex-state-Lab A").textContent).toBe("Stopped");
    fireEvent.click(row.getByRole("button", { name: "Set up TRex config" }));
    const dialog = within(await screen.findByRole("dialog", { name: "TRex config Lab A" }));
    expect(dialog.getByText(HELP.intro)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Load from the host" })).toBeDisabled();
    expect(await dialog.findByText("The host has no config file.")).toBeInTheDocument();

    fireEvent.click(await dialog.findByRole("button", { name: "Guided setup" }));
    const ports = within(dialog.getByRole("table", { name: "TRex ports" }));
    expect(ports.getByLabelText("Port 0 interface")).toHaveValue("03:00.0");
    expect(ports.getByLabelText("Port 2 type")).toHaveValue("linux");
    expect(ports.getByLabelText("Port 3 type")).toHaveValue("dummy");
    expect(dialog.getByText(HELP.kindLinux)).toBeInTheDocument();
    const nics = within(dialog.getByRole("table", { name: "Host NICs" }));
    expect(nics.getByText("In use by Linux")).toBeInTheDocument();

    // an odd number of ports blocks the next step, with the reason
    fireEvent.click(ports.getByRole("button", { name: "Remove port 3" }));
    expect(dialog.getByText(/even number of ports \(3 now\)/)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Next" })).toBeDisabled();
    fireEvent.click(dialog.getByRole("button", { name: "Add dummy port" }));

    fireEvent.click(dialog.getByRole("button", { name: "Next" })); // Addresses
    expect(dialog.getByText(HELP.addresses)).toBeInTheDocument();
    expect(dialog.getByLabelText("Port 0 IP")).toHaveValue("1.1.1.1");
    fireEvent.change(dialog.getByLabelText("Port 0 gateway"), { target: { value: "10.0.0.1" } });
    fireEvent.click(dialog.getByRole("button", { name: "Next" })); // CPU
    expect(dialog.getByText(HELP.cores)).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Next" })); // More
    expect(dialog.getByText(HELP.prefix)).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Next" })); // Review

    const yaml = await dialog.findByLabelText("TRex config YAML");
    await waitFor(() => expect(yaml).toHaveTextContent("03:00.1"));
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bridge.callsTo("PUT", "/trex-config")).toHaveLength(1));
    const sent = (bridge.callsTo("PUT", "/trex-config")[0].body as { config: TrexConfig }).config;
    expect(sent.interfaces).toEqual([
      "03:00.0",
      "03:00.1",
      "--vdev=net_af_packet0,iface=enp130s0f0",
      "dummy",
    ]);
    expect(sent.port_info?.[0]).toEqual({ ip: "1.1.1.1", default_gw: "10.0.0.1" });
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "TRex config Lab A" })).not.toBeInTheDocument(),
    );
    expect(await row.findByText("Config: GUI")).toBeInTheDocument();
    expect(row.getByRole("button", { name: "TRex config" })).toBeInTheDocument();
  });

  it("a start without config opens the guided setup, not an error", async () => {
    const { bridge, row } = await renderWith();
    bridge.on("POST /daemon/start", () => ({
      status: 409,
      json: { code: "trex_config_missing", message: "no TRex config on 10.0.0.5" },
    }));
    fireEvent.click(row.getByRole("button", { name: "Start ASTF" }));
    const dialog = within(await screen.findByRole("dialog", { name: "TRex config Lab A" }));
    expect(dialog.getByText(/TRex did not start: the host has no TRex config/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("a saved config opens at the review; import, YAML edit and save-and-start", async () => {
    const { bridge, row } = await renderWith({
      daemon: { ...DAEMON, trex_config: LOOPBACK },
      daemon_status: daemonStatus({ config: "gui" }),
    });
    fireEvent.click(row.getByRole("button", { name: "TRex config" }));
    const dialog = within(await screen.findByRole("dialog", { name: "TRex config Lab A" }));
    const yaml = await dialog.findByLabelText("TRex config YAML");
    await waitFor(() => expect(yaml).toHaveTextContent("iface=trex0"));

    // edit the YAML by hand: a wrong file is explained and nothing changes
    fireEvent.click(dialog.getByRole("button", { name: "Edit YAML" }));
    fireEvent.change(dialog.getByLabelText("Edit TRex config YAML"), { target: { value: "bad" } });
    fireEvent.click(dialog.getByRole("button", { name: "Apply YAML" }));
    expect(await dialog.findByText("TRex config not valid")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(dialog.getByRole("button", { name: "Discard YAML changes" }));

    // import a file from the Source step: unknown keys are kept
    fireEvent.click(dialog.getByRole("button", { name: /Source/ }));
    const input = dialog.getByLabelText("TRex config file to import");
    fireEvent.change(input, {
      target: { files: [new File(["- version: 2"], "trex_cfg.yaml")] },
    });
    await waitFor(() => expect(dialog.getByLabelText("TRex config YAML")).toHaveTextContent("05:00.0"));
    expect(dialog.getByLabelText("TRex config YAML")).toHaveTextContent("rx_desc");

    fireEvent.click(dialog.getByRole("button", { name: "Save and start ASTF" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/daemon/start")).toHaveLength(1));
    const sent = (bridge.callsTo("PUT", "/trex-config")[0].body as { config: TrexConfig }).config;
    expect(sent).toMatchObject({ interfaces: ["05:00.0", "05:00.1"], rx_desc: 1024 });
    expect(bridge.callsTo("POST", "/daemon/start")[0].body).toEqual({ mode: "ASTF", connect: true });
  });

  it("the GUI config can be removed (back to the host's file)", async () => {
    const { bridge, row } = await renderWith({
      daemon: { ...DAEMON, trex_config: LOOPBACK },
      daemon_status: daemonStatus({ config: "gui" }),
    });
    fireEvent.click(row.getByRole("button", { name: "TRex config" }));
    const dialog = within(await screen.findByRole("dialog", { name: "TRex config Lab A" }));
    fireEvent.click(dialog.getByRole("button", { name: /Source/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Remove GUI config" }));
    fireEvent.click(dialog.getByRole("button", { name: "Yes, remove it" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/trex-config")[0]?.body).toEqual({ config: null }),
    );
  });

  it("saved while TRex runs: Save and restart asks; Later keeps a notice; Restart TRex (#51)", async () => {
    const { bridge, row } = await renderWith({
      connected: true,
      daemon: { ...DAEMON, trex_config: LOOPBACK },
      daemon_status: daemonStatus({ config: "gui", running: true, mode: "ASTF", state: "Running" }),
    });
    expect(row.queryByTestId("trex-config-pending-Lab A")).not.toBeInTheDocument();
    expect(row.queryByRole("button", { name: "Restart TRex" })).not.toBeInTheDocument();
    fireEvent.click(row.getByRole("button", { name: "TRex config" }));
    const dialog = within(await screen.findByRole("dialog", { name: "TRex config Lab A" }));
    await waitFor(() => expect(dialog.getByLabelText("TRex config YAML")).toHaveTextContent("iface=trex0"));
    expect(dialog.queryByRole("button", { name: /Save and start/ })).not.toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Save and restart ASTF" }));

    // saved first, then asked: TRex restarts only on confirmation
    const ask = within(await screen.findByRole("dialog", { name: 'Restart TRex on "Lab A"?' }));
    expect(bridge.callsTo("PUT", "/trex-config")).toHaveLength(1);
    expect(ask.getByText(/TRex uses it after a restart/)).toBeInTheDocument();
    expect(ask.getByText(/in ASTF mode/)).toBeInTheDocument();
    fireEvent.click(ask.getByRole("button", { name: "Later" }));
    expect(bridge.callsTo("POST", "/daemon/restart")).toHaveLength(0);

    // the notice stays until the restart
    expect(await row.findByTestId("trex-config-pending-Lab A")).toHaveTextContent(
      "Config changed: restart TRex to apply",
    );
    fireEvent.click(row.getByRole("button", { name: "Restart TRex" }));
    const again = within(await screen.findByRole("dialog", { name: 'Restart TRex on "Lab A"?' }));
    expect(again.queryByText(/TRex uses it after a restart/)).not.toBeInTheDocument();
    fireEvent.click(again.getByRole("button", { name: "Restart TRex" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/daemon/restart")[0]?.body).toEqual({
        mode: "ASTF",
        connect: true,
      }),
    );
    await waitFor(() =>
      expect(row.queryByTestId("trex-config-pending-Lab A")).not.toBeInTheDocument(),
    );
  });
});
