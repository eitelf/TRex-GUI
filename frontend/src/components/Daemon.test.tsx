// Issue #30: start/stop TRex through its daemon and pick STL or ASTF on the Server page.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { DaemonSettings } from "../api/types";
import { daemonStatus, installFakeBridge, serverState } from "../test/fakeBridge";
import { trexStateText } from "./ServerDatabase";
import { DEFAULT_DAEMON } from "./ServerForm";

const DAEMON: DaemonSettings = { ...DEFAULT_DAEMON, software: true, cores: 1 };

async function renderWith(over: Parameters<typeof serverState>[0] = {}) {
  window.location.hash = "#/server";
  const bridge = installFakeBridge({
    servers: [serverState({ daemon: DAEMON, daemon_status: daemonStatus(), ...over })],
  });
  render(<App />);
  const row = within(await screen.findByTestId("server-Lab A"));
  return { bridge, row };
}

describe("TRex daemon (#30)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("state text", () => {
    expect(trexStateText({ daemon: null, daemon_status: null })).toBe("—");
    expect(trexStateText({ daemon: DAEMON, daemon_status: null })).toBe("checking…");
    expect(trexStateText({ daemon: DAEMON, daemon_status: daemonStatus() })).toBe("Stopped");
    expect(
      trexStateText({
        daemon: DAEMON,
        daemon_status: daemonStatus({ running: true, mode: "ASTF" }),
      }),
    ).toBe("Running · ASTF");
    expect(
      trexStateText({ daemon: DAEMON, daemon_status: daemonStatus({ reachable: false }) }),
    ).toBe("Daemon unreachable");
  });

  it("a stopped TRex can be started in STL or ASTF; start connects", async () => {
    const { bridge, row } = await renderWith();
    expect(row.getByTestId("trex-state-Lab A")).toHaveTextContent("Stopped");
    // the entry's default mode comes first and is the primary action
    const buttons = row.getAllByRole("button", { name: /^Start / }).map((b) => b.textContent);
    expect(buttons).toEqual(["Start ASTF", "Start STL"]); // ASTF is the default (#34)
    fireEvent.click(row.getByRole("button", { name: "Start ASTF" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/daemon/start")[0]?.body).toEqual({
        mode: "ASTF",
        connect: true,
      }),
    );
    expect(await row.findByText("Running · ASTF")).toBeInTheDocument();
    expect(row.getByText(/Connected/)).toBeInTheDocument();
    expect(row.queryByRole("button", { name: /^Start / })).not.toBeInTheDocument();
  });

  it("stop asks first, then stops TRex; the log can be read", async () => {
    const { bridge, row } = await renderWith({
      connected: true,
      daemon_status: daemonStatus({ running: true, mode: "STL", state: "Running" }),
    });
    fireEvent.click(row.getByRole("button", { name: "TRex log" }));
    const logDialog = await screen.findByRole("dialog", { name: "TRex log Lab A" });
    expect(logDialog).toHaveTextContent("Starting TRex v3.08");
    fireEvent.click(within(logDialog).getByRole("button", { name: "Close" }));

    fireEvent.click(row.getByRole("button", { name: "Stop TRex" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("every session ends");
    fireEvent.click(within(dialog).getByRole("button", { name: "Stop TRex" }));
    await waitFor(() => expect(bridge.callsTo("POST", "/daemon/stop")).toHaveLength(1));
    expect(await row.findByText("Stopped")).toBeInTheDocument();
  });

  it("unreachable daemon: no start buttons, a clear state", async () => {
    const { row } = await renderWith({
      daemon_status: daemonStatus({ reachable: false, message: "no TRex daemon at 10.0.0.5:8090" }),
    });
    expect(row.getByTestId("trex-state-Lab A")).toHaveTextContent("Daemon unreachable");
    expect(row.queryByRole("button", { name: /^Start / })).not.toBeInTheDocument();
  });

  it("the form sets up the daemon (mode, options) for an entry", async () => {
    window.location.hash = "#/server";
    const bridge = installFakeBridge({ servers: [] });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Add server" }));
    const form = within(screen.getByRole("form", { name: "Save server" }));
    fireEvent.change(form.getByLabelText("Host"), { target: { value: "10.0.0.9" } });
    fireEvent.click(form.getByLabelText(/TRex daemon runs on this host/));
    fireEvent.change(form.getByLabelText("Default mode"), { target: { value: "ASTF" } });
    fireEvent.change(form.getByLabelText("Config file on the host"), {
      target: { value: "/etc/trex_cfg_4.yaml" },
    });
    fireEvent.change(form.getByLabelText("Cores (-c)"), { target: { value: "2" } });
    fireEvent.click(form.getByLabelText(/Software mode/));
    fireEvent.click(form.getByRole("button", { name: "Save server" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/servers")[0]?.body).toMatchObject({
        host: "10.0.0.9",
        daemon: {
          port: 8090,
          mode: "ASTF",
          cfg: "/etc/trex_cfg_4.yaml",
          cores: 2,
          software: true,
          extra_args: "",
        },
      }),
    );
  });
});
