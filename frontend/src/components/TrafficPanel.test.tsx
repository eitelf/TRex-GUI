// Issue #7: STL traffic control.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PortInfo } from "../api/types";
import { apiError, installFakeBridge, port } from "../test/fakeBridge";

const mine = (id: number, over: Partial<PortInfo> = {}) =>
  port(id, { acquired: true, owner: "me", ...over });

async function renderWith(ports: PortInfo[]) {
  const bridge = installFakeBridge({ connected: true, ports });
  render(<App />);
  await screen.findByRole("region", { name: "Traffic" });
  await screen.findByTestId("state-0");
  return bridge;
}

const button = (name: string) => screen.getByRole("button", { name });

describe("STL traffic control (#7)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("disables traffic actions when the selected ports are not acquired", async () => {
    await renderWith([port(0, { stream_count: 1 }), port(1)]);
    fireEvent.change(screen.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    expect(button("Stop")).toBeDisabled(); // nothing is transmitting (Stop needs no ownership, #16)
    expect(button("Stop")).toHaveAttribute("title", "No selected port is transmitting");
    for (const name of [
      "Load profile",
      "Remove all streams",
      "Start",
      "Pause",
      "Resume",
      "Update rate",
    ]) {
      expect(button(name)).toBeDisabled();
      expect(button(name)).toHaveAttribute("title", "All selected ports must be acquired");
    }
  });

  it("loads a profile with tunables onto the selected ports and shows stream counts", async () => {
    const bridge = await renderWith([mine(0), mine(1)]);
    fireEvent.change(screen.getByLabelText(/Profile file/), {
      target: { value: "/opt/trex/stl/udp_1pkt_simple.py" },
    });
    fireEvent.change(screen.getByLabelText(/Tunables/), {
      target: { value: "pps=1000\n--size=64\nmode=fast" },
    });
    bridge.state.ports = [mine(0, { state: "streams", stream_count: 1 }), mine(1, { state: "streams", stream_count: 1 })];
    fireEvent.click(button("Load profile"));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toEqual({
        path: "/opt/trex/stl/udp_1pkt_simple.py",
        ports: [0, 1],
        tunables: { pps: 1000, size: 64, mode: "fast" },
      }),
    );
    await waitFor(() => expect(screen.getByTestId("streams-0")).toHaveTextContent("1"));
    expect(screen.getByTestId("state-1")).toHaveTextContent("Streams loaded");
  });

  it("rejects malformed tunables without calling the bridge", async () => {
    const bridge = await renderWith([mine(0)]);
    fireEvent.change(screen.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    fireEvent.change(screen.getByLabelText(/Tunables/), { target: { value: "oops" } });
    fireEvent.click(button("Load profile"));
    expect(await screen.findByText(/expected key=value/)).toBeInTheDocument();
    expect(bridge.callsTo("POST", "/traffic/profile")).toHaveLength(0);
  });

  it("shows profile load errors", async () => {
    const bridge = await renderWith([mine(0)]);
    bridge.on("POST /traffic/profile", apiError(422, "invalid_profile", "file not found"));
    fireEvent.change(screen.getByLabelText(/Profile file/), { target: { value: "/nope.py" } });
    fireEvent.click(button("Load profile"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Profile could not be loaded/);
  });

  it("starts with multiplier, duration and force", async () => {
    const bridge = await renderWith([mine(0, { state: "streams", stream_count: 1 })]);
    fireEvent.change(screen.getByLabelText("Multiplier"), { target: { value: "10kpps" } });
    fireEvent.change(screen.getByLabelText("Duration (s)"), { target: { value: "30" } });
    fireEvent.click(screen.getByLabelText(/Force/));
    fireEvent.click(button("Start"));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/start")[0]?.body).toEqual({
        ports: [0],
        mult: "10kpps",
        duration: 30,
        force: true,
      }),
    );
  });

  it("enables stop/pause/update while transmitting and resume while paused", async () => {
    const bridge = await renderWith([mine(0, { state: "transmitting", stream_count: 1 })]);
    expect(button("Start")).toBeDisabled(); // active and no force
    expect(button("Resume")).toBeDisabled();
    expect(button("Remove all streams")).toBeDisabled(); // not while active
    fireEvent.change(screen.getByLabelText("Multiplier"), { target: { value: "50%" } });
    fireEvent.click(button("Update rate"));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/update")[0]?.body).toEqual({
        ports: [0],
        mult: "50%",
        force: false,
      }),
    );
    bridge.state.ports = [mine(0, { state: "paused", stream_count: 1 })];
    fireEvent.click(button("Pause"));
    await waitFor(() => expect(button("Resume")).toBeEnabled());
    expect(bridge.callsTo("POST", "/traffic/pause")[0]?.body).toEqual({ ports: [0] });
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(bridge.callsTo("POST", "/traffic/stop")).toHaveLength(1));
  });

  it("removes all streams from idle acquired ports", async () => {
    const bridge = await renderWith([mine(0, { state: "streams", stream_count: 3 })]);
    fireEvent.click(button("Remove all streams"));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/remove-streams")[0]?.body).toEqual({ ports: [0] }),
    );
  });
});
