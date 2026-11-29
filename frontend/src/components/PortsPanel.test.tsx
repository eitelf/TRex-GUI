// Issue #6: ports view.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { installFakeBridge, port } from "../test/fakeBridge";

async function renderConnected(ports = [port(0), port(1, { owner: "bob" })]) {
  const bridge = installFakeBridge({ connected: true, ports });
  render(<App />);
  await screen.findByRole("region", { name: "Ports" });
  await screen.findByTestId("state-0");
  return bridge;
}

describe("ports view (#6)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("shows id, driver, speed, link, owner, state, service mode and streams", async () => {
    await renderConnected([
      port(0, { owner: "me", acquired: true, state: "transmitting", stream_count: 2 }),
      port(1, { owner: "bob", link_up: false, service_mode: true }),
    ]);
    const table = screen.getByRole("table", { name: "Port list" });
    for (const h of ["Port", "Driver", "Speed", "Link", "Owner", "State", "Service", "Streams"])
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent(/0.*net_memif.*10 Gb\/s.*Up.*me.*you.*Transmitting.*Off.*2/);
    expect(rows[2]).toHaveTextContent(/1.*Down.*bob.*Idle.*On.*0/);
  });

  it("acquires and releases the selected ports", async () => {
    const bridge = await renderConnected([port(0), port(1)]);
    fireEvent.click(screen.getByLabelText("Select port 1")); // deselect 1
    fireEvent.click(screen.getByRole("button", { name: "Acquire" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/acquire")[0]?.body).toEqual({ ports: [0], force: false }),
    );
    bridge.state.ports = [port(0, { acquired: true, owner: "me" }), port(1)];
    fireEvent.click(screen.getByRole("button", { name: "Acquire" })); // triggers refresh
    await screen.findByText("you");
    fireEvent.click(screen.getByRole("button", { name: "Release" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/release")[0]?.body).toEqual({ ports: [0] }),
    );
  });

  it("force acquire asks for confirmation and names the current owner", async () => {
    const bridge = await renderConnected();
    fireEvent.click(screen.getByRole("button", { name: "Force acquire…" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Port 1 is owned by bob");

    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(bridge.callsTo("POST", "/ports/acquire")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Force acquire…" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Force acquire" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/acquire")[0]?.body).toEqual({
        ports: [0, 1],
        force: true,
      }),
    );
  });

  it("toggles service mode (only for acquired ports)", async () => {
    const bridge = await renderConnected([port(0, { acquired: true, owner: "me" }), port(1)]);
    const on = screen.getByRole("button", { name: "Service mode on" });
    expect(on).toBeDisabled(); // port 1 is selected but not acquired
    fireEvent.click(screen.getByLabelText("Select port 1"));
    expect(on).toBeEnabled();
    fireEvent.click(on);
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/service-mode")[0]?.body).toEqual({
        ports: [0],
        enabled: true,
      }),
    );
  });

  it("updates port state live from the bridge WebSocket", async () => {
    const bridge = await renderConnected([port(0, { acquired: true, owner: "me" })]);
    expect(screen.getByTestId("state-0")).toHaveTextContent("Idle");
    await waitFor(() => expect(bridge.ws()).toBeDefined());
    act(() =>
      bridge.ws()!.push({
        type: "ports",
        data: [port(0, { acquired: true, owner: "me", state: "paused", stream_count: 1 })],
      }),
    );
    expect(screen.getByTestId("state-0")).toHaveTextContent("Paused");
    expect(screen.getByTestId("streams-0")).toHaveTextContent("1");
  });
});

describe("ports owned elsewhere (#16)", () => {
  beforeEach(() => {
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("shows an unknown stream count instead of 0 for foreign running ports", async () => {
    await renderConnected([port(0, { owner: "console", state: "transmitting", stream_count: 0 })]);
    expect(screen.getByTestId("streams-0")).toHaveTextContent("?");
  });
});
