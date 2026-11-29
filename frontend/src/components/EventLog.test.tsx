// Issue #10: event & error log.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { event, installFakeBridge, port } from "../test/fakeBridge";

const rows = () =>
  within(screen.getByRole("table", { name: "Events" }))
    .getAllByRole("row")
    .slice(1);

describe("event log (#10)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/logs";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("shows bridge history with timestamp, severity, source and message (also when disconnected)", async () => {
    const bridge = installFakeBridge();
    bridge.state.events = [
      event(1, { message: "Port 0 job done" }),
      event(2, { severity: "error", source: "api", message: "[timeout] session/connect: no answer" }),
    ];
    render(<App />);
    await waitFor(() => expect(rows()).toHaveLength(2));
    const [newest, oldest] = rows();
    expect(newest).toHaveTextContent(/\d\d:\d\d:\d\d\.\d{3}/);
    expect(newest).toHaveTextContent(/✖\s*Error/);
    expect(newest).toHaveTextContent("API");
    expect(newest).toHaveTextContent("session/connect: no answer");
    expect(oldest).toHaveTextContent(/●\s*Info.*TRex server.*Port 0 job done/);
  });

  it("appends live events and de-duplicates them against history by seq", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [port(0)] });
    bridge.state.events = [event(1)];
    render(<App />);
    await waitFor(() => expect(rows()).toHaveLength(1));
    await waitFor(() => expect(bridge.ws()).toBeDefined());
    act(() => bridge.ws()!.push({ type: "events", data: [event(1), event(2, { severity: "warning" })] }));
    expect(rows()).toHaveLength(2);
    expect(rows()[0]).toHaveTextContent(/▲\s*Warning.*event 2/);
  });

  it("filters by severity and text", async () => {
    const bridge = installFakeBridge();
    bridge.state.events = [
      event(1, { message: "link up" }),
      event(2, { severity: "warning", message: "subscriber timeout" }),
      event(3, { severity: "error", message: "port 1 is owned by bob" }),
    ];
    render(<App />);
    await waitFor(() => expect(rows()).toHaveLength(3));

    fireEvent.click(screen.getByRole("button", { name: /Info \(1\)/ }));
    expect(rows()).toHaveLength(2);
    expect(screen.getByRole("button", { name: /Info \(1\)/ })).toHaveAttribute("aria-pressed", "false");

    fireEvent.change(screen.getByLabelText("Filter events"), { target: { value: "BOB" } });
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toHaveTextContent("owned by bob");

    fireEvent.change(screen.getByLabelText("Filter events"), { target: { value: "nothing" } });
    expect(screen.getByText("No events match the filter.")).toBeInTheDocument();
  });

  it("clear empties the log (and the bridge history); newer events still appear", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [port(0)] });
    bridge.state.events = [event(1), event(2)];
    render(<App />);
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.getByText("No events yet.")).toBeInTheDocument();
    await waitFor(() => expect(bridge.callsTo("POST", "/events/clear")).toHaveLength(1));

    await waitFor(() => expect(bridge.ws()).toBeDefined());
    act(() => bridge.ws()!.push({ type: "events", data: [event(2), event(3)] }));
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toHaveTextContent("event 3");
  });

  it("logs errors the bridge cannot record (bridge unreachable) as UI errors", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [port(0)] });
    bridge.on("POST /ports/acquire", () => {
      throw new TypeError("Failed to fetch");
    });
    window.location.hash = "#/traffic";
    render(<App />);
    await screen.findByTestId("state-0");
    fireEvent.click(screen.getByRole("button", { name: "Acquire" }));
    await screen.findByRole("alert"); // error banner on the Traffic page
    fireEvent.click(screen.getByRole("link", { name: /Logs/ }));
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(rows()[0]).toHaveTextContent(/Error.*UI.*Bridge not reachable: Failed to fetch/);
  });
});
