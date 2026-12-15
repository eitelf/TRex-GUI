// Issue #17: pages (Server, Traffic, Telemetry, Logs) and issue #16: global Stop.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { parseHash } from "../lib/router";
import { event, installFakeBridge, port } from "../test/fakeBridge";
import { planStop } from "./StopControl";

const nav = () => screen.getByRole("navigation", { name: "Main" });
const link = (name: RegExp | string) => within(nav()).getByRole("link", { name });

async function go(name: string) {
  fireEvent.click(link(new RegExp(`^${name}`)));
  await waitFor(() => expect(link(new RegExp(`^${name}`))).toHaveAttribute("aria-current", "page"));
}

describe("pages (#17)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("has Server, Traffic, Telemetry, Logs and Reports; Server is the default", () => {
    installFakeBridge();
    render(<App />);
    expect(within(nav()).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Server",
      "Traffic Profile",
      "Telemetry",
      "Logs",
      "Reports", // test reports (#31)
    ]);
    expect(link("Server")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("region", { name: "Server database" })).toBeInTheDocument();
    expect(document.title).toBe("Server · TRex GUI");
  });

  it("links the API docs (Swagger UI) next to the Theme picker, in a new tab (#47)", () => {
    installFakeBridge();
    render(<App />);
    const a = screen.getByRole("link", { name: "API docs" });
    expect(a).toHaveAttribute("href", "/api/docs");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
    expect(nav()).not.toContainElement(a);
    expect(a.parentElement).toContainElement(screen.getByRole("combobox", { name: "Theme" }));
  });

  it("each page shows only its own content; hash URLs work (bookmark / back)", async () => {
    installFakeBridge({ connected: true, ports: [port(0)] });
    render(<App />);
    await screen.findByTestId("server-version-Lab A");
    expect(screen.queryByRole("region", { name: "Ports" })).not.toBeInTheDocument();

    await go("Traffic Profile");
    expect(window.location.hash).toBe("#/traffic");
    expect(await screen.findByRole("region", { name: "Ports" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Traffic Ports 0↔1" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Connection" })).not.toBeInTheDocument();

    await go("Telemetry");
    expect(screen.getByRole("region", { name: "Telemetry" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Ports" })).not.toBeInTheDocument();

    await go("Logs");
    expect(screen.getByRole("region", { name: "Event log" })).toBeInTheDocument();
    expect(document.title).toBe("Logs · TRex GUI");

    act(() => {
      window.location.hash = "#/traffic"; // like browser back / a bookmark
    });
    await waitFor(() => expect(link("Traffic Profile")).toHaveAttribute("aria-current", "page"));
  });

  it("pages that need a connection say so and link to Server; Logs works without one", async () => {
    const bridge = installFakeBridge();
    bridge.state.events = [event(1, { message: "earlier event" })];
    window.location.hash = "#/traffic";
    render(<App />);
    expect(screen.getByText(/No TRex server connected/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connect one on the Server page" })).toHaveAttribute(
      "href",
      "#/server",
    );
    await go("Logs");
    expect(await screen.findByText("earlier event")).toBeInTheDocument();
  });

  it("keeps live data while switching pages (chart history survives)", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [port(0)] });
    window.location.hash = "#/telemetry";
    render(<App />);
    await waitFor(() => expect(bridge.ws()).toBeDefined());
    const { snapshot } = await import("../test/fakeBridge");
    act(() => bridge.ws()!.push({ type: "stats", data: snapshot(100, 1000) }));
    await go("Logs");
    act(() => bridge.ws()!.push({ type: "stats", data: snapshot(101, 2000) }));
    await go("Telemetry");
    expect(screen.getByRole("img", { name: /^Transmitted \(TX\)/ })).toHaveAccessibleName(
      /Port 0 1.34 Mbps/,
    );
  });

  it("Logs tab shows the number of errors", async () => {
    const bridge = installFakeBridge();
    bridge.state.events = [event(1, { severity: "error" }), event(2), event(3, { severity: "error" })];
    render(<App />);
    expect(await within(nav()).findByLabelText("2 errors")).toHaveTextContent("2");
  });

  it("unknown hashes fall back to Server", () => {
    expect(parseHash("#/nope")).toBe("server");
    expect(parseHash("#/telemetry")).toBe("telemetry");
    expect(parseHash("")).toBe("server");
  });
});

describe("global Stop (#16)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/server";
  });
  afterEach(() => vi.unstubAllGlobals());

  const stopAll = () => screen.getByRole("button", { name: /Stop traffic/ });

  it("is visible on every page and enabled only while something is running", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [port(0), port(1)] });
    render(<App />);
    await screen.findByTestId("server-version-Lab A");
    expect(stopAll()).toBeDisabled();
    await waitFor(() => expect(bridge.ws()).toBeDefined());
    act(() =>
      bridge.ws()!.push({
        type: "ports",
        data: [port(0), port(1, { state: "transmitting", owner: "console", stream_count: 1 })],
      }),
    );
    expect(stopAll()).toBeEnabled();
    expect(stopAll()).toHaveTextContent("Stop traffic (1 port)");
    for (const page of ["Traffic Profile", "Telemetry", "Logs"]) {
      await go(page);
      expect(stopAll()).toBeEnabled();
    }
  });

  it("stops own traffic directly", async () => {
    const bridge = installFakeBridge({
      connected: true,
      ports: [port(0, { acquired: true, owner: "me", state: "transmitting", stream_count: 1 }), port(1)],
    });
    render(<App />);
    await waitFor(() => expect(stopAll()).toBeEnabled());
    fireEvent.click(stopAll());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/stop")[0]?.body).toEqual({ ports: [0], force: false }),
    );
  });

  it("asks before taking over traffic started by someone else, then forces the stop", async () => {
    const bridge = installFakeBridge({
      connected: true,
      ports: [
        port(0, { acquired: true, owner: "me", state: "paused", stream_count: 1 }),
        port(1, { owner: "console", state: "transmitting", stream_count: 1 }),
      ],
    });
    render(<App />);
    await waitFor(() => expect(stopAll()).toHaveTextContent("Stop traffic (2 ports)"));
    fireEvent.click(stopAll());
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Port 1: transmitting, owner console");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(bridge.callsTo("POST", "/traffic/stop")).toHaveLength(0);

    fireEvent.click(stopAll());
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Take over and stop" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/stop")[0]?.body).toEqual({ ports: [0, 1], force: true }),
    );
  });

  it("Traffic page Stop works on selected running ports even if not acquired", async () => {
    window.location.hash = "#/traffic";
    const bridge = installFakeBridge({
      connected: true,
      ports: [port(0, { owner: "script", state: "transmitting", stream_count: 2 }), port(1)],
    });
    render(<App />);
    const stop = await screen.findByRole("button", { name: "Stop" });
    await waitFor(() => expect(stop).toBeEnabled()); // ports load when the server is shown
    fireEvent.click(stop);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Take over and stop" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/stop")[0]?.body).toEqual({ ports: [0], force: true }),
    );
  });

  it("planStop picks running ports and flags the foreign ones", () => {
    const srv = { id: "a", name: "A" };
    expect(planStop(srv, [port(0), port(1)])).toBeNull();
    const plan = planStop(srv, [
      port(0, { acquired: true, state: "transmitting" }),
      port(1, { state: "paused", owner: "x" }),
      port(2),
    ])!;
    expect(plan.ports).toEqual([0, 1]);
    expect(plan.foreign.map((p) => p.port_id)).toEqual([1]);
  });
});
