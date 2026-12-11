// Issue #44: after Start, the Telemetry page of that traffic opens (an option, on by default).
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PortInfo } from "../api/types";
import { getOpenTelemetry } from "../lib/prefs";
import { hrefFor, parseParams } from "../lib/router";
import {
  apiError,
  installFakeBridge,
  port,
  portStats,
  SERVER,
  serverState,
  snapshot,
  SRV,
} from "../test/fakeBridge";

const loaded = (id: number): PortInfo =>
  port(id, { acquired: true, owner: "me", state: "streams", stream_count: 1 });

async function renderFour() {
  window.location.hash = "#/traffic";
  const bridge = installFakeBridge({
    ports: [0, 1, 2, 3].map(loaded),
    servers: [serverState({ connected: true, info: { ...SERVER, port_count: 4 } })],
  });
  render(<App />);
  await screen.findByTestId("state-0");
  return bridge;
}

const card = async (name: string) => within(await screen.findByRole("region", { name }));

describe("open Telemetry after Start (#44)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("router: page parameters round-trip and the page id ignores them", () => {
    const href = hrefFor("telemetry", { server: "a b", group: "Ports 2↔3" });
    expect(parseParams(href)).toEqual({ server: "a b", group: "Ports 2↔3" });
    expect(hrefFor("telemetry")).toBe("#/telemetry");
    expect(parseParams("#/telemetry")).toEqual({});
  });

  it("STL: Start opens Telemetry with only the ports of that group; Show all ports", async () => {
    const bridge = await renderFour();
    const b = await card("Traffic Ports 2↔3");
    expect(b.getByLabelText("Open Telemetry after start")).toBeChecked();
    fireEvent.click(b.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(window.location.hash.startsWith("#/telemetry?")).toBe(true));
    expect(parseParams(window.location.hash)).toEqual({ server: SRV, group: "Ports 2↔3" });
    expect(bridge.callsTo("POST", "/traffic/start")[0]?.body).toMatchObject({ ports: [2, 3] });

    await waitFor(() => expect(bridge.ws()).toBeDefined());
    const four = snapshot(100, 1000);
    four.ports["2"] = portStats(2, { tx_pps: 500, opackets: 50_000 });
    four.ports["3"] = portStats(3, { rx_pps: 500, ipackets: 50_000 });
    act(() => bridge.ws()!.push({ type: "stats", data: four }));
    const bar = await screen.findByRole("status", { name: "Port group filter" });
    expect(bar).toHaveTextContent("Group Ports 2↔3 · ports 2 → 3");
    const scope = screen.getByRole("combobox", { name: "Scope" });
    const options = () => within(scope).getAllByRole("option").map((o) => o.textContent);
    expect(options()).toEqual(["All ports (one line each)", "Total of all ports", "Port 2", "Port 3"]);

    fireEvent.click(within(bar).getByRole("button", { name: "Show all ports" }));
    await waitFor(() => expect(window.location.hash).toBe(`#/telemetry?server=${SRV}`));
    expect(screen.queryByRole("status", { name: "Port group filter" })).not.toBeInTheDocument();
    expect(options()).toHaveLength(6);
  });

  it("option off: Start keeps the Traffic page; the option is shared and kept", async () => {
    const bridge = await renderFour();
    const a = await card("Traffic Ports 0↔1");
    fireEvent.click(a.getByLabelText("Open Telemetry after start"));
    expect(getOpenTelemetry()).toBe(false);
    const b = await card("Traffic Ports 2↔3");
    expect(b.getByLabelText("Open Telemetry after start")).not.toBeChecked();
    fireEvent.click(a.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/traffic/start")).toHaveLength(1));
    expect(window.location.hash).toBe("#/traffic");
  });

  it("a failed Start stays on the Traffic page", async () => {
    const bridge = await renderFour();
    bridge.on("POST /traffic/start", apiError(409, "invalid_state", "no streams"));
    fireEvent.click((await card("Traffic Ports 0↔1")).getByRole("button", { name: "Start" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(window.location.hash).toBe("#/traffic");
  });
});
