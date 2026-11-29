// Issue #5: connection manager.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { apiError, installFakeBridge } from "../test/fakeBridge";

describe("connection manager (#5)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/server";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("has host, ports (4501/4500), username and timeout fields with defaults", () => {
    installFakeBridge();
    render(<App />);
    expect(screen.getByLabelText("Host")).toHaveValue("127.0.0.1");
    expect(screen.getByLabelText("RPC port")).toHaveValue(4501);
    expect(screen.getByLabelText("Async port")).toHaveValue(4500);
    expect(screen.getByLabelText("Username")).toHaveValue("trex-gui");
    expect(screen.getByLabelText("Timeout (s)")).toHaveValue(null);
  });

  it("connects with the form values and shows server version and system info", async () => {
    const bridge = installFakeBridge();
    render(<App />);
    fireEvent.change(screen.getByLabelText("Host"), { target: { value: "10.0.0.5" } });
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "alice" } });
    fireEvent.change(screen.getByLabelText("Timeout (s)"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByTestId("server-version")).toHaveTextContent("v3.08");
    expect(screen.getByText("Nov  5 2025", { normalizer: (s) => s })).toBeInTheDocument();
    expect(bridge.callsTo("POST", "/session/connect")[0].body).toEqual({
      host: "10.0.0.5",
      sync_port: 4501,
      async_port: 4500,
      username: "alice",
      sync_timeout: 7,
      async_timeout: 7,
    });
    // remembered for next time
    expect(JSON.parse(localStorage.getItem("trex-gui.connection")!).host).toBe("10.0.0.5");
  });

  it.each([
    ["connection_failed", 502, /Connection refused or host unreachable/],
    ["timeout", 504, /did not respond in time/],
    ["api_version_mismatch", 502, /API version mismatch/],
  ])("shows a distinct message for %s", async (code, status, title) => {
    const bridge = installFakeBridge();
    bridge.on("POST /session/connect", apiError(status, code, `server said ${code}`));
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(title);
    expect(alert).toHaveTextContent(`server said ${code}`);
    expect(screen.queryByTestId("server-version")).not.toBeInTheDocument();
  });

  it("restores an existing bridge session and can disconnect", async () => {
    const bridge = installFakeBridge({ connected: true });
    render(<App />);
    expect(await screen.findByTestId("server-version")).toHaveTextContent("v3.08");
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(await screen.findByRole("button", { name: "Connect" })).toBeInTheDocument();
    await waitFor(() => expect(bridge.callsTo("POST", "/session/disconnect")).toHaveLength(1));
  });
});
