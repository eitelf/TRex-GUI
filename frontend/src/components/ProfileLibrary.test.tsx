// Issue #15: profile library (TRex examples + custom folders).
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { apiError, installFakeBridge, port } from "../test/fakeBridge";
import { filterProfiles, tunablesText } from "./ProfileLibrary";
import { CATALOG } from "../test/fakeBridge";

const mine = (id: number) => port(id, { acquired: true, owner: "me" });

async function renderConnected() {
  const bridge = installFakeBridge({ connected: true, ports: [mine(0), mine(1)] });
  render(<App />);
  const list = await screen.findByRole("listbox", { name: "Profile library" });
  return { bridge, list };
}

describe("profile library (#15)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("lists TRex examples and custom profiles grouped by source and folder", async () => {
    const { list } = await renderConnected();
    const groups = within(list).getAllByRole("group");
    expect(groups.map((g) => g.getAttribute("label"))).toEqual([
      "TRex examples",
      "TRex examples › hlt",
      "Custom: /profiles",
    ]);
    expect(within(list).getAllByRole("option")).toHaveLength(4);
    expect(within(list).getByRole("option", { name: /bench\.py — Benchmark profile/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Profile source")).toHaveTextContent("TRex examples (3)");
  });

  it("filters by source and by text", async () => {
    const { list } = await renderConnected();
    fireEvent.change(screen.getByLabelText("Profile source"), { target: { value: "Custom: /profiles" } });
    expect(within(list).getAllByRole("option")).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("Profile source"), { target: { value: "all" } });
    fireEvent.change(screen.getByLabelText("Search profiles"), { target: { value: "BENCHMARK" } });
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "bench.py — Benchmark profile with selectable field engine",
    ]);
  });

  it("picking a profile fills the path, shows its tunables and inserts defaults", async () => {
    const { bridge, list } = await renderConnected();
    fireEvent.change(list, { target: { value: "/opt/trex/stl/bench.py" } });
    expect(screen.getByLabelText(/Profile file/)).toHaveValue("/opt/trex/stl/bench.py");
    const details = screen.getByLabelText("Selected profile");
    expect(details).toHaveTextContent("Benchmark profile with selectable field engine");
    const tun = within(details).getByRole("table", { name: "Tunables" });
    expect(tun).toHaveTextContent(/size.*64.*int.*packet size/);
    expect(tun).toHaveTextContent(/vm.*var1, var2/);
    expect(tun).toHaveTextContent(/src.*required/);

    fireEvent.click(screen.getByRole("button", { name: "Insert defaults into tunables" }));
    expect(screen.getByLabelText(/Tunables \(key=value/)).toHaveValue("size=64\nsrc=");

    fireEvent.change(screen.getByLabelText(/Tunables \(key=value/), {
      target: { value: "size=128\nsrc=16.0.0.1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toEqual({
        path: "/opt/trex/stl/bench.py",
        ports: [0, 1],
        tunables: { size: 128, src: "16.0.0.1" },
        directions: { 0: 0, 1: 1 },
      }),
    );
  });

  it("a typed custom path still works and clears the library selection", async () => {
    const { bridge, list } = await renderConnected();
    fireEvent.change(list, { target: { value: "/opt/trex/stl/bench.py" } });
    fireEvent.change(screen.getByLabelText(/Profile file/), { target: { value: "/tmp/mine.py" } });
    expect(screen.queryByLabelText("Selected profile")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toMatchObject({ path: "/tmp/mine.py" }),
    );
  });

  it("explains an empty library and shows source errors", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [mine(0), mine(1)] });
    bridge.state.catalog = {
      sources: [{ label: "Custom: /nope", path: "/nope", count: 0, error: "folder not found" }],
      profiles: [],
    };
    render(<App />);
    expect(await screen.findByText(/No STL profiles found/)).toBeInTheDocument();
    expect(screen.getByText(/Custom: \/nope: folder not found/)).toBeInTheDocument();
  });

  it("shows an error with retry when the library cannot be loaded", async () => {
    const bridge = installFakeBridge({ connected: true, ports: [mine(0), mine(1)] });
    bridge.on("GET /profiles", apiError(500, "trex_error", "scan failed"));
    render(<App />);
    expect(await screen.findByText(/Profile library unavailable: scan failed/)).toBeInTheDocument();
    bridge.on("GET /profiles", () => ({ json: CATALOG }));
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("listbox", { name: "Profile library" })).toBeInTheDocument();
  });

  it("helpers", () => {
    expect(filterProfiles(CATALOG.profiles, "all", "hlt").map((p) => p.name)).toEqual([
      "hlt/hlt_udp_ports.py",
    ]);
    expect(tunablesText(CATALOG.profiles[1].tunables)).toBe("size=64\nsrc=");
  });
});
