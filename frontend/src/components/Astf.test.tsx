// Issue #8: ASTF servers — traffic card, library filtered to ASTF, flow counters and latency.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PortInfo } from "../api/types";
import {
  astfStats,
  installFakeBridge,
  port,
  SERVER,
  serverState,
  snapshot,
} from "../test/fakeBridge";
import { formatCps } from "./AstfFlows";
import { astfMult, astfPhase } from "./AstfTrafficPanel";

const ASTF = { ...SERVER, mode: "ASTF" };
const mine = (id: number, over: Partial<PortInfo> = {}) =>
  port(id, { acquired: true, owner: "me", ...over });

async function renderAstf(ports: PortInfo[], hash = "#/traffic") {
  window.location.hash = hash;
  const bridge = installFakeBridge({
    ports,
    servers: [serverState({ connected: true, info: ASTF })],
  });
  render(<App />);
  if (hash === "#/traffic") await screen.findByTestId("state-0");
  else await screen.findByRole("region", { name: "Server Lab A" });
  return bridge;
}

describe("ASTF (#8)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("helpers", () => {
    expect(astfPhase([port(0), port(1)])).toBe("idle");
    expect(astfPhase([port(0, { state: "streams" }), port(1, { state: "streams" })])).toBe(
      "loaded",
    );
    expect(astfPhase([port(0, { state: "transmitting" }), port(1, { state: "streams" })])).toBe(
      "transmitting",
    );
    expect(astfMult("2.5")).toBe(2.5);
    expect(astfMult("50%")).toBeNull();
    expect(astfMult("0")).toBeNull();
    expect(formatCps(5.29)).toBe("5.3");
    expect(formatCps(12_400)).toBe("12.40 k");
  });

  it("shows the ASTF card instead of port groups, with client/server sides", async () => {
    await renderAstf([port(0), port(1)]);
    expect(screen.getByText("ASTF")).toHaveClass("badge");
    expect(screen.getByTestId("mode-Lab A")).toHaveTextContent("Advanced Stateful (ASTF)");
    expect(screen.queryByRole("region", { name: "Port groups" })).not.toBeInTheDocument();
    const card = within(screen.getByRole("region", { name: "Traffic ASTF" }));
    expect(card.getByTestId("astf-summary")).toHaveTextContent(
      "Client side: port 0 · server side: port 1 · no profile loaded",
    );
    expect(screen.getByTestId("role-0")).toHaveTextContent("Client side");
    expect(screen.getByTestId("role-1")).toHaveTextContent("Server side");
    // only ASTF profiles in the library
    const library = await card.findByRole("listbox", { name: "Profile library" });
    expect(
      within(library)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["http_simple.py — HTTP flows from a capture"]);
    // nothing is owned yet
    expect(card.getByRole("button", { name: "Start" })).toBeDisabled();
    expect(card.getByRole("button", { name: "Start" })).toHaveAttribute(
      "title",
      "Acquire all ports first (ASTF runs on the whole server)",
    );
  });

  it("acquires all ports, loads a profile and starts with ASTF options", async () => {
    const bridge = await renderAstf([port(0), port(1)]);
    const card = within(screen.getByRole("region", { name: "Traffic ASTF" }));
    bridge.state.ports = [mine(0), mine(1)];
    fireEvent.click(card.getByRole("button", { name: "Acquire all ports" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/acquire")[0]?.body).toEqual({
        ports: [0, 1],
        force: false,
      }),
    );
    await waitFor(() => expect(card.getByRole("button", { name: "Load profile" })).toBeDisabled()); // no path yet
    fireEvent.change(await card.findByRole("listbox", { name: "Profile library" }), {
      target: { value: "/opt/trex/astf/http_simple.py" },
    });
    bridge.state.ports = [mine(0, { state: "streams" }), mine(1, { state: "streams" })];
    fireEvent.click(card.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toEqual({
        path: "/opt/trex/astf/http_simple.py",
        ports: [0, 1],
        tunables: {},
      }),
    );
    await waitFor(() =>
      expect(card.getByTestId("astf-summary")).toHaveTextContent("profile loaded"),
    );
    fireEvent.change(card.getByLabelText(/^Multiplier/), { target: { value: "20" } });
    fireEvent.change(card.getByLabelText("Duration (s)"), { target: { value: "60" } });
    fireEvent.change(card.getByLabelText("Latency (packets/s)"), { target: { value: "100" } });
    fireEvent.click(card.getByLabelText(/No close/));
    fireEvent.click(card.getByRole("button", { name: "Start" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/astf/start")[0]?.body).toEqual({
        mult: 20,
        duration: 60,
        latency_pps: 100,
        nc: true,
        ipv6: false,
      }),
    );
    // #44: the Telemetry page of the server opens (ASTF: no port group)
    await waitFor(() => expect(window.location.hash).toBe("#/telemetry?server=srv1"));
    window.location.hash = "#/traffic";
    const again = within(await screen.findByRole("region", { name: "Traffic ASTF" }));
    // ASTF multipliers are numbers: "50%" can't be sent
    fireEvent.change(again.getByLabelText(/^Multiplier/), { target: { value: "50%" } });
    expect(again.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("ports: no single-port selection, all or none (#36)", async () => {
    const bridge = await renderAstf([port(0, { owner: "other" }), port(1)]);
    const panel = within(screen.getByRole("region", { name: "Ports" }));
    expect(screen.getByTestId("astf-ports-note")).toHaveTextContent("all ports or none");
    expect(panel.queryByRole("checkbox", { name: /Select/ })).not.toBeInTheDocument();
    bridge.state.ports = [mine(0), mine(1)];
    fireEvent.click(panel.getByRole("button", { name: "Force acquire all…" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(screen.getByRole("dialog")).toHaveTextContent("Port 0 is owned by other");
    fireEvent.click(dialog.getByRole("button", { name: "Force acquire" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/acquire")[0]?.body).toEqual({
        ports: [0, 1],
        force: true,
      }),
    );
    await waitFor(() => expect(panel.getByRole("button", { name: "Release all" })).toBeEnabled());
    fireEvent.click(panel.getByRole("button", { name: "Release all" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/release")[0]?.body).toEqual({ ports: [0, 1] }),
    );
  });

  it("updates the rate, stops and clears the profile", async () => {
    const tx = { state: "transmitting" as const };
    const bridge = await renderAstf([mine(0, tx), mine(1, tx)]);
    const card = within(screen.getByRole("region", { name: "Traffic ASTF" }));
    expect(card.queryByRole("button", { name: "Pause" })).not.toBeInTheDocument(); // no pause in ASTF
    fireEvent.change(card.getByLabelText(/^Multiplier/), { target: { value: "5" } });
    fireEvent.click(card.getByRole("button", { name: "Update rate" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/update")[0]?.body).toEqual({
        ports: [0, 1],
        mult: "5",
        force: false,
      }),
    );
    bridge.state.ports = [mine(0, { state: "streams" }), mine(1, { state: "streams" })];
    fireEvent.click(card.getByRole("button", { name: "Stop" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/stop")[0]?.body).toEqual({
        ports: [0, 1],
        force: false,
      }),
    );
    await waitFor(() => expect(card.getByRole("button", { name: "Clear profile" })).toBeEnabled());
    fireEvent.click(card.getByRole("button", { name: "Clear profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/remove-streams")[0]?.body).toEqual({ ports: [0, 1] }),
    );
  });

  it("telemetry shows flow counters, errors and latency instead of pg_id", async () => {
    const bridge = await renderAstf([mine(0), mine(1)], "#/telemetry");
    const ws = bridge.ws()!;
    ws.push({ type: "stats", data: snapshot(100, 1000) });
    ws.push({
      type: "astf",
      server: "srv1",
      data: astfStats({
        profile_state: "transmitting",
        cps: 5.29,
        expected_cps: 5.55,
        client: {
          ...astfStats().client,
          active_flows: 34,
          connects: 33,
          tx_bytes: 8466,
          errors: { err_cwf: 3 },
        },
        server: { ...astfStats().server, active_flows: 33, connects: 33, tx_bytes: 994914 },
        latency: [
          {
            port: 1,
            tx_pkts: 171,
            rx_pkts: 81,
            min_usec: 10,
            avg_usec: 12938,
            max_usec: 33011,
            jitter_usec: 7727,
            seq_errors: 122,
            histogram: {},
          },
        ],
      }),
    });
    const flows = await screen.findByRole("region", { name: "Flows (ASTF)" });
    expect(within(flows).getByTestId("astf-tiles")).toHaveTextContent(
      /Connections\/s5\.3expected 5\.5/,
    );
    expect(within(flows).getByTestId("astf-Connections")).toHaveTextContent("33 opened33 accepted");
    expect(within(flows).getByTestId("astf-TX bytes")).toHaveTextContent("8,466994,914");
    expect(within(flows).getByRole("table", { name: "ASTF errors" })).toHaveTextContent(
      "Clienterr_cwf3",
    );
    expect(screen.getByTestId("astf-latency-1")).toHaveTextContent(
      /181.*10 µs.*12\.94 ms.*33\.01 ms.*7\.73 ms.*122/,
    );
    expect(
      screen.queryByRole("region", { name: "Per-stream statistics (pg_id)" }),
    ).not.toBeInTheDocument();
  });

  it("an STL server keeps the STL card and only STL profiles", async () => {
    window.location.hash = "#/traffic";
    installFakeBridge({ connected: true, ports: [mine(0), mine(1)] });
    render(<App />);
    const lib = await screen.findByRole("listbox", { name: "Profile library" });
    expect(within(lib).queryByText(/http_simple/)).not.toBeInTheDocument();
    expect(screen.getByText("Stateless")).toHaveClass("badge");
    expect(screen.queryByRole("region", { name: "Traffic ASTF" })).not.toBeInTheDocument();
  });

  it("keeps the ASTF form until the profile is cleared (#48)", async () => {
    const st = { state: "streams" as const };
    const bridge = await renderAstf([mine(0), mine(1)]);
    let card = within(screen.getByRole("region", { name: "Traffic ASTF" }));
    fireEvent.change(card.getByLabelText(/Profile file/), {
      target: { value: "/opt/trex/astf/http_simple.py" },
    });
    fireEvent.change(card.getByLabelText(/Tunables/), { target: { value: "size=1" } });
    fireEvent.change(card.getByLabelText(/^Multiplier/), { target: { value: "20" } });
    fireEvent.change(card.getByLabelText("Latency (packets/s)"), { target: { value: "100" } });
    fireEvent.click(card.getByLabelText(/No close/));
    bridge.state.ports = [mine(0, st), mine(1, st)];
    fireEvent.click(card.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(card.getByTestId("loaded-astf")).toHaveTextContent(
        "Loaded: /opt/trex/astf/http_simple.py · tunables size=1",
      ),
    );
    cleanup();
    render(<App />);
    card = within(await screen.findByRole("region", { name: "Traffic ASTF" }));
    expect(card.getByLabelText(/Profile file/)).toHaveValue("/opt/trex/astf/http_simple.py");
    expect(card.getByLabelText(/^Multiplier/)).toHaveValue("20");
    expect(card.getByLabelText("Latency (packets/s)")).toHaveValue(100);
    expect(card.getByLabelText(/No close/)).toBeChecked();
    await waitFor(() => expect(card.getByRole("button", { name: "Clear profile" })).toBeEnabled());
    bridge.state.ports = [mine(0), mine(1)];
    fireEvent.click(card.getByRole("button", { name: "Clear profile" }));
    await waitFor(() => expect(card.queryByTestId("loaded-astf")).not.toBeInTheDocument());
    expect(card.getByLabelText(/Profile file/)).toHaveValue("");
    expect(card.getByLabelText(/^Multiplier/)).toHaveValue("1");
    expect(card.getByLabelText(/No close/)).not.toBeChecked();
  });
});
