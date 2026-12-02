// Issue #18: server database on the Server page (and #5: connecting, distinct errors).
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { apiError, installFakeBridge, port, SERVER, serverState } from "../test/fakeBridge";
import { formatWhen } from "./ServerDatabase";

const table = () => screen.getByRole("table", { name: "Saved servers" });
const row = (name: string) => screen.getByTestId(`server-${name}`);

describe("server database (#18)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/server";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("lists saved servers with address, user, last connected and status", async () => {
    installFakeBridge({
      servers: [
        serverState({ id: "a", name: "Lab A", connected: true, info: SERVER, last_connected_at: Date.now() / 1000 - 120 }),
        serverState({ id: "b", name: "Lab B", host: "10.0.0.9", sync_port: 4511, async_port: 4510 }),
      ],
    });
    render(<App />);
    await waitFor(() => expect(within(table()).getAllByRole("row")).toHaveLength(3));
    expect(row("Lab A")).toHaveTextContent(/Lab A.*10\.0\.0\.5:4501.*me.*2 min ago.*Connected · v3\.08/);
    expect(row("Lab B")).toHaveTextContent(/Lab B.*10\.0\.0\.9:4511.*never.*Disconnected/);
    expect(within(row("Lab A")).getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(within(row("Lab B")).getByRole("button", { name: "Connect" })).toBeInTheDocument();
  });

  it("adds a server with a human name (host as name if left empty)", async () => {
    const bridge = installFakeBridge({ servers: [] });
    render(<App />);
    expect(await screen.findByText(/No servers saved yet/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add server" }));
    const form = screen.getByRole("form", { name: "Save server" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "  Rack 3  " } });
    fireEvent.change(within(form).getByLabelText("Host"), { target: { value: "trex3.lab" } });
    fireEvent.change(within(form).getByLabelText("RPC port"), { target: { value: "4601" } });
    fireEvent.change(within(form).getByLabelText("Timeout (s)"), { target: { value: "8" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save server" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/servers")[0]?.body).toEqual({
        name: "Rack 3", // trimmed
        host: "trex3.lab",
        sync_port: 4601,
        async_port: 4500,
        username: "trex-gui",
        sync_timeout: 8,
        daemon: null, // not managed by a TRex daemon (#30)
      }),
    );
    expect(await screen.findByTestId("server-Rack 3")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add server" }));
    const f2 = screen.getByRole("form", { name: "Save server" });
    fireEvent.change(within(f2).getByLabelText("Host"), { target: { value: "10.9.9.9" } });
    fireEvent.click(within(f2).getByRole("button", { name: "Save server" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/servers")[1]?.body).toMatchObject({ name: "10.9.9.9" }));
  });

  it("shows a name conflict from the bridge in the form", async () => {
    const bridge = installFakeBridge();
    bridge.on("POST /servers", apiError(409, "name_conflict", "a server named 'Lab A' already exists"));
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Add server" }));
    const form = screen.getByRole("form", { name: "Save server" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Lab A" } });
    fireEvent.change(within(form).getByLabelText("Host"), { target: { value: "x" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save server" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("already exists");
  });

  it("edits a server", async () => {
    const bridge = installFakeBridge();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Lab A" }));
    const form = screen.getByRole("form", { name: "Save changes to Lab A" });
    expect(within(form).getByLabelText("Host")).toHaveValue("10.0.0.5");
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Lab A (rack 1)" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save changes to Lab A" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/servers/:id", "srv1")[0]?.body).toMatchObject({
        name: "Lab A (rack 1)",
        host: "10.0.0.5",
      }),
    );
  });

  it("deletes a server only after confirmation", async () => {
    const bridge = installFakeBridge();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Lab A" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent('Delete server "Lab A"?');
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(bridge.callsTo("DELETE", "/servers/:id")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Delete Lab A" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(bridge.callsTo("DELETE", "/servers/:id", "srv1")).toHaveLength(1));
    expect(await screen.findByText(/No servers saved yet/)).toBeInTheDocument();
  });

  it("connects, shows server details, and disconnects (#5)", async () => {
    const bridge = installFakeBridge();
    render(<App />);
    fireEvent.click(await within(await screen.findByTestId("server-Lab A")).findByRole("button", { name: "Connect" }));
    expect(await screen.findByTestId("server-version-Lab A")).toHaveTextContent("v3.08");
    const details = screen.getByRole("region", { name: "Server details Lab A" });
    expect(details).toHaveTextContent(/Build date.*Nov\s+5 2025.*Mode.*STL.*Ports.*2/);
    expect(bridge.callsTo("POST", "/connect", "srv1")).toHaveLength(1);
    expect(screen.getByLabelText("Server shown")).toHaveDisplayValue(/Lab A/);
    fireEvent.click(within(row("Lab A")).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/disconnect", "srv1")).toHaveLength(1));
    expect(await screen.findByText("No server connected")).toBeInTheDocument();
  });

  it.each([
    ["connection_failed", 502, /Connection refused or host unreachable/],
    ["timeout", 504, /did not respond in time/],
    ["api_version_mismatch", 502, /API version mismatch/],
  ])("shows a distinct message for %s (#5)", async (code, status, title) => {
    const bridge = installFakeBridge();
    bridge.on("POST /connect", apiError(status, code, `server said ${code}`));
    render(<App />);
    fireEvent.click(await within(await screen.findByTestId("server-Lab A")).findByRole("button", { name: "Connect" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(title);
    expect(alert).toHaveTextContent("Lab A:");
    expect(alert).toHaveTextContent(`server said ${code}`);
  });

  it("updates live when another browser changes the database", async () => {
    const bridge = installFakeBridge();
    render(<App />);
    await screen.findByTestId("server-Lab A");
    await waitFor(() => expect(bridge.ws()).toBeDefined());
    act(() =>
      bridge.ws()!.push({ type: "servers", data: [serverState(), serverState({ id: "x", name: "Added elsewhere" })] }),
    );
    expect(screen.getByTestId("server-Added elsewhere")).toBeInTheDocument();
  });

  it("formatWhen", () => {
    const now = 1_700_000_000_000;
    expect(formatWhen(null, now)).toBe("never");
    expect(formatWhen(now / 1000 - 10, now)).toBe("just now");
    expect(formatWhen(now / 1000 - 3 * 3600, now)).toBe("3 h ago");
  });
});

describe("multi-server view (#18)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  const two = () =>
    installFakeBridge({
      servers: [
        serverState({ id: "a", name: "Lab A", connected: true, info: SERVER }),
        serverState({ id: "b", name: "Lab B", connected: true, info: SERVER, host: "10.0.0.9" }),
        serverState({ id: "c", name: "Lab C" }),
      ],
    });

  it("shows one server by default and can switch which one", async () => {
    const bridge = two();
    bridge.state.portsBy = { a: [port(0, { owner: "alice" })], b: [port(0, { owner: "bob" })] };
    render(<App />);
    expect(await screen.findByRole("region", { name: "Server Lab A" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Server Lab B" })).not.toBeInTheDocument();
    expect(await screen.findByText("alice")).toBeInTheDocument();
    const sel = screen.getByLabelText("Server shown");
    expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Lab A · v3.08",
      "Lab B · v3.08",
    ]); // only connected servers
    fireEvent.change(sel, { target: { value: "b" } });
    expect(await screen.findByRole("region", { name: "Server Lab B" })).toBeInTheDocument();
    expect(await screen.findByText("bob")).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("trex-gui.view")!).primary).toBe("b");
  });

  it("can show several servers at once, each with its own panels", async () => {
    const bridge = two();
    render(<App />);
    await screen.findByRole("region", { name: "Server Lab A" });
    fireEvent.click(screen.getByLabelText("Multiple servers"));
    fireEvent.click(screen.getByLabelText("Show Lab B"));
    const a = await screen.findByRole("region", { name: "Server Lab A" });
    const b = await screen.findByRole("region", { name: "Server Lab B" });
    expect(within(a).getByRole("region", { name: "Ports" })).toBeInTheDocument();
    expect(within(b).getByRole("region", { name: "Traffic Ports 0↔1" })).toBeInTheDocument();
    // commands go to the right server
    fireEvent.click(within(b).getByRole("button", { name: "Acquire" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/ports/acquire", "b")).toHaveLength(1));
    expect(bridge.callsTo("POST", "/ports/acquire", "a")).toHaveLength(0);
    // at least one server stays shown
    fireEvent.click(screen.getByLabelText("Show Lab A"));
    fireEvent.click(screen.getByLabelText("Show Lab B"));
    expect(screen.getByLabelText("Show Lab B")).toBeChecked();
  });

  it("telemetry and logs follow the servers shown", async () => {
    const bridge = two();
    bridge.state.events = [
      { timestamp: 1, severity: "error", source: "api", message: "A broke", seq: 1, server: "a" },
      { timestamp: 2, severity: "error", source: "api", message: "B broke", seq: 2, server: "b" },
      { timestamp: 3, severity: "info", source: "bridge", message: "bridge wide", seq: 3, server: null },
    ];
    window.location.hash = "#/logs";
    render(<App />);
    expect(await screen.findByText("A broke")).toBeInTheDocument();
    expect(screen.getByText("bridge wide")).toBeInTheDocument();
    expect(screen.queryByText("B broke")).not.toBeInTheDocument();
    expect(screen.getByRole("row", { name: /A broke/ })).toHaveTextContent("Lab A");
    expect(screen.getByLabelText("1 errors")).toBeInTheDocument(); // Logs tab: errors in view
    fireEvent.click(screen.getByLabelText(/All servers/));
    expect(screen.getByText("B broke")).toBeInTheDocument();
  });

  it("header Stop covers the servers shown and names the server in the takeover dialog", async () => {
    const bridge = two();
    bridge.state.portsBy = {
      a: [port(0, { state: "transmitting", owner: "console" })],
      b: [port(0, { state: "transmitting", acquired: true, owner: "me" })],
    };
    render(<App />);
    const stop = await screen.findByRole("button", { name: /Stop traffic/ });
    await waitFor(() => expect(stop).toHaveTextContent("Stop traffic (1 port)")); // only Lab A shown
    fireEvent.click(screen.getByLabelText("Multiple servers"));
    fireEvent.click(screen.getByLabelText("Show Lab B"));
    await waitFor(() => expect(stop).toHaveTextContent("Stop traffic (2 ports)"));
    fireEvent.click(stop);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Lab A · Port 0: transmitting, owner console");
    fireEvent.click(within(dialog).getByRole("button", { name: "Take over and stop" }));
    await waitFor(() => {
      expect(bridge.callsTo("POST", "/traffic/stop", "a")[0]?.body).toEqual({ ports: [0], force: true });
      expect(bridge.callsTo("POST", "/traffic/stop", "b")[0]?.body).toEqual({ ports: [0], force: false });
    });
  });
});
