// Issue #7: STL traffic control; since #21 per port group (source + destination port).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PortGroup, PortInfo } from "../api/types";
import { groupDirections, txPorts } from "./TrafficPanel";
import { apiError, installFakeBridge, port, SERVER, serverState } from "../test/fakeBridge";

const mine = (id: number, over: Partial<PortInfo> = {}) =>
  port(id, { acquired: true, owner: "me", ...over });

const PAIR = "Traffic Ports 0↔1";

async function renderWith(ports: PortInfo[], groups: PortGroup[] | null = null, portCount = 2) {
  const info = { ...SERVER, port_count: portCount };
  const bridge = installFakeBridge({
    ports,
    servers: [serverState({ connected: true, info, port_groups: groups })],
  });
  render(<App />);
  await screen.findByTestId("state-0");
  return bridge;
}

const panel = async (name = PAIR) => within(await screen.findByRole("region", { name }));

describe("STL traffic control per port group (#7, #21)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("txPorts / groupDirections: source forward, destination reverse", () => {
    const g = { name: "g", src: [3], dst: [2], bidirectional: true };
    expect(txPorts(g)).toEqual([3, 2]);
    expect(txPorts({ ...g, bidirectional: false })).toEqual([3]);
    expect(groupDirections(g)).toEqual({ 3: 0, 2: 1 });
  });

  it("disables traffic actions until both ports of the group are acquired", async () => {
    const bridge = await renderWith([mine(0, { stream_count: 1 }), port(1)]);
    const p = await panel();
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    expect(p.getByRole("button", { name: "Stop" })).toBeDisabled(); // nothing is transmitting
    for (const name of ["Load profile", "Remove all streams", "Start", "Pause", "Resume", "Update rate"]) {
      expect(p.getByRole("button", { name })).toBeDisabled();
      expect(p.getByRole("button", { name })).toHaveAttribute(
        "title",
        "Acquire all ports of the group first (port 0, port 1)",
      );
    }
    fireEvent.click(p.getByRole("button", { name: "Acquire group" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/acquire")[0]?.body).toEqual({ ports: [0, 1], force: false }),
    );
  });

  it("loads a profile onto both ports with source/destination directions", async () => {
    const bridge = await renderWith([mine(0), mine(1)]);
    const p = await panel();
    fireEvent.change(p.getByLabelText(/Profile file/), {
      target: { value: "/opt/trex/stl/udp_1pkt_simple.py" },
    });
    fireEvent.change(p.getByLabelText(/Tunables/), {
      target: { value: "pps=1000\n--size=64\nmode=fast" },
    });
    bridge.state.ports = [
      mine(0, { state: "streams", stream_count: 1 }),
      mine(1, { state: "streams", stream_count: 1 }),
    ];
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toEqual({
        path: "/opt/trex/stl/udp_1pkt_simple.py",
        ports: [0, 1],
        tunables: { pps: 1000, size: 64, mode: "fast" },
        directions: { 0: 0, 1: 1 },
      }),
    );
    await waitFor(() => expect(screen.getByTestId("streams-0")).toHaveTextContent("1"));
    expect(screen.getByTestId("state-1")).toHaveTextContent("Streams loaded");
  });

  it("one-direction group: only the source sends", async () => {
    const g = [{ name: "A", src: [1], dst: [0], bidirectional: false }];
    const bridge = await renderWith([mine(0), mine(1, { state: "streams", stream_count: 1 })], g);
    const p = await panel("Traffic A");
    expect(p.getByTestId("group-summary-A")).toHaveTextContent(
      "Source 1 → destination 0 (pairs 1 → 0) · one direction",
    );
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toMatchObject({
        ports: [1],
        directions: { 1: 0, 0: 1 },
      }),
    );
    fireEvent.click(p.getByRole("button", { name: "Start" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/start")[0]?.body).toMatchObject({ ports: [1] }),
    );
  });

  it("several groups on a 4-port server, each with its own controls", async () => {
    const bridge = await renderWith([mine(0), mine(1), mine(2), mine(3)], null, 4);
    const a = await panel();
    const b = await panel("Traffic Ports 2↔3");
    fireEvent.change(b.getByLabelText(/Profile file/), { target: { value: "/p/imix.py" } });
    fireEvent.click(b.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toMatchObject({
        ports: [2, 3],
        directions: { 2: 0, 3: 1 },
      }),
    );
    expect(a.getByLabelText(/Profile file/)).not.toHaveValue("/p/imix.py");
  });

  it("rejects malformed tunables without calling the bridge", async () => {
    const bridge = await renderWith([mine(0), mine(1)]);
    const p = await panel();
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    fireEvent.change(p.getByLabelText(/Tunables/), { target: { value: "oops" } });
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    expect(await screen.findByText(/expected key=value/)).toBeInTheDocument();
    expect(bridge.callsTo("POST", "/traffic/profile")).toHaveLength(0);
  });

  it("shows profile load errors", async () => {
    const bridge = await renderWith([mine(0), mine(1)]);
    bridge.on("POST /traffic/profile", apiError(422, "invalid_profile", "file not found"));
    const p = await panel();
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/nope.py" } });
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Profile could not be loaded/);
  });

  it("starts with multiplier, duration and force", async () => {
    const loaded = { state: "streams" as const, stream_count: 1 };
    const bridge = await renderWith([mine(0, loaded), mine(1, loaded)]);
    const p = await panel();
    fireEvent.change(p.getByLabelText("Multiplier"), { target: { value: "10kpps" } });
    fireEvent.change(p.getByLabelText("Duration (s)"), { target: { value: "30" } });
    fireEvent.click(p.getByLabelText(/Force/));
    fireEvent.click(p.getByRole("button", { name: "Start" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/start")[0]?.body).toEqual({
        ports: [0, 1],
        mult: "10kpps",
        duration: 30,
        force: true,
      }),
    );
  });

  it("enables stop/pause/update while transmitting and resume while paused", async () => {
    const tx = { state: "transmitting" as const, stream_count: 1 };
    const bridge = await renderWith([mine(0, tx), mine(1, tx)]);
    const p = await panel();
    const button = (name: string) => p.getByRole("button", { name });
    expect(button("Start")).toBeDisabled(); // active and no force
    expect(button("Resume")).toBeDisabled();
    expect(button("Remove all streams")).toBeDisabled(); // not while active
    fireEvent.change(p.getByLabelText("Multiplier"), { target: { value: "50%" } });
    fireEvent.click(button("Update rate"));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/update")[0]?.body).toEqual({
        ports: [0, 1],
        mult: "50%",
        force: false,
      }),
    );
    const paused = { state: "paused" as const, stream_count: 1 };
    bridge.state.ports = [mine(0, paused), mine(1, paused)];
    fireEvent.click(button("Pause"));
    await waitFor(() => expect(button("Resume")).toBeEnabled());
    expect(bridge.callsTo("POST", "/traffic/pause")[0]?.body).toEqual({ ports: [0, 1] });
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(bridge.callsTo("POST", "/traffic/stop")).toHaveLength(1));
  });

  it("removes all streams from both ports of the group", async () => {
    const bridge = await renderWith([mine(0, { state: "streams", stream_count: 3 }), mine(1)]);
    const p = await panel();
    fireEvent.click(p.getByRole("button", { name: "Remove all streams" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/remove-streams")[0]?.body).toEqual({ ports: [0, 1] }),
    );
  });

  it("keeps profile, tunables, multiplier and duration until the streams are removed (#48)", async () => {
    const G = "loaded-Ports 0↔1";
    const bridge = await renderWith([mine(0), mine(1)]);
    let p = await panel();
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    fireEvent.change(p.getByLabelText(/Tunables/), { target: { value: "pps=1000\nsize=64" } });
    fireEvent.change(p.getByLabelText(/^Multiplier/), { target: { value: "10kpps" } });
    fireEvent.change(p.getByLabelText("Duration (s)"), { target: { value: "30" } });
    bridge.state.ports = [
      mine(0, { state: "streams", stream_count: 1 }),
      mine(1, { state: "streams", stream_count: 1 }),
    ];
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(p.getByTestId(G)).toHaveTextContent("Loaded: /p/udp.py · tunables pps=1000, size=64"),
    );
    // a page change (for example to Telemetry after Start) or a reload mounts the page again
    cleanup();
    render(<App />);
    p = await panel();
    expect(p.getByLabelText(/Profile file/)).toHaveValue("/p/udp.py");
    expect(p.getByLabelText(/Tunables/)).toHaveValue("pps=1000\nsize=64");
    expect(p.getByLabelText(/^Multiplier/)).toHaveValue("10kpps");
    expect(p.getByLabelText("Duration (s)")).toHaveValue(30);
    expect(p.getByTestId(G)).not.toHaveTextContent("not on TRex");
    // the unload resets the form
    bridge.state.ports = [mine(0), mine(1)];
    fireEvent.click(p.getByRole("button", { name: "Remove all streams" }));
    await waitFor(() => expect(p.queryByTestId(G)).not.toBeInTheDocument());
    expect(p.getByLabelText(/Tunables/)).toHaveValue("");
    expect(p.getByLabelText(/^Multiplier/)).toHaveValue("1");
    expect(p.getByLabelText("Duration (s)")).toHaveValue(null);
    expect(localStorage.getItem("trex-gui.traffic.srv1.stl.Ports 0↔1")).toBeNull();
  });

  it("input made while the unload runs stays; only the Loaded note goes (#48)", async () => {
    localStorage.setItem(
      "trex-gui.traffic.srv1.stl.Ports 0↔1",
      JSON.stringify({ path: "/p/a.py", mult: "5", loaded: { path: "/p/a.py", tunables: "" } }),
    );
    const bridge = await renderWith([
      mine(0, { state: "streams", stream_count: 1 }),
      mine(1, { state: "streams", stream_count: 1 }),
    ]);
    const p = await panel();
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const fetchNow = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("/traffic/remove-streams")) await gate;
      return fetchNow(input, init);
    });
    fireEvent.click(p.getByRole("button", { name: "Remove all streams" }));
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/next.py" } });
    bridge.state.ports = [mine(0), mine(1)];
    release();
    await waitFor(() => expect(p.queryByTestId("loaded-Ports 0↔1")).not.toBeInTheDocument());
    expect(p.getByLabelText(/Profile file/)).toHaveValue("/p/next.py");
    expect(p.getByLabelText(/^Multiplier/)).toHaveValue("5");
  });

  it("tells when the loaded profile is not on TRex any more; bad stored fields take defaults (#48)", async () => {
    localStorage.setItem(
      "trex-gui.traffic.srv1.stl.Ports 0↔1",
      JSON.stringify({ path: "/p/a.py", mult: 5, loaded: { path: "/p/a.py", tunables: "" } }),
    );
    await renderWith([mine(0), mine(1)]);
    const p = await panel();
    expect(p.getByTestId("loaded-Ports 0↔1")).toHaveTextContent(
      "Loaded: /p/a.py · not on TRex now",
    );
    expect(p.getByLabelText(/Profile file/)).toHaveValue("/p/a.py");
    expect(p.getByLabelText(/^Multiplier/)).toHaveValue("1"); // a number, not text: the default
  });
});
