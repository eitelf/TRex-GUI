// Issue #21: port groups (source + destination), stored with the server entry.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { apiError, installFakeBridge, port, SERVER, serverState } from "../test/fakeBridge";
import { groupProblems, ungroupedPorts } from "./PortGroupsEditor";

const FOUR = { ...SERVER, port_count: 4 };

async function renderFour() {
  const bridge = installFakeBridge({
    ports: [port(0), port(1), port(2), port(3)],
    servers: [serverState({ connected: true, info: FOUR })],
  });
  render(<App />);
  const card = within(await screen.findByRole("region", { name: "Port groups" }));
  return { bridge, card };
}

describe("port groups (#21)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("validation helpers", () => {
    const g = (name: string, src: number, dst: number) => ({ name, src, dst, bidirectional: true });
    expect(groupProblems([g("A", 0, 1), g("B", 2, 3)], [0, 1, 2, 3])).toEqual([]);
    expect(groupProblems([g("A", 0, 0)], [0, 1])).toEqual([
      '"A": source and destination must be different ports.',
    ]);
    expect(groupProblems([g("A", 0, 1), g("a", 1, 2)], [0, 1, 2])).toEqual([
      'Duplicate group name "a".',
      'Port 1 is in "A" and "a"; a port can be in one group only.',
    ]);
    expect(groupProblems([g(" ", 0, 5)], [0, 1])).toEqual([
      "Every group needs a name.",
      '"(unnamed)": port 5 does not exist.',
    ]);
    expect(ungroupedPorts([port(0), port(1), port(2)], [g("A", 0, 1)])).toEqual([2]);
  });

  it("shows TRex's default pairs and one traffic card per group", async () => {
    const { card } = await renderFour();
    expect(card.getByText(/Using TRex's default pairs/)).toBeInTheDocument();
    expect(card.getByTestId("group-Ports 0↔1")).toHaveTextContent("Port 0Port 1Both directions");
    expect(card.getByTestId("group-Ports 2↔3")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Traffic Ports 0↔1" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Traffic Ports 2↔3" })).toBeInTheDocument();
  });

  it("edits groups (source, destination, direction) and saves them on the GUI server", async () => {
    const { bridge, card } = await renderFour();
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.click(card.getByRole("button", { name: "Remove group Ports 2↔3" }));
    fireEvent.click(card.getByRole("button", { name: "Add group" }));
    fireEvent.change(card.getByLabelText("Name of group 2"), { target: { value: "Uplink" } });
    fireEvent.change(card.getByLabelText("Source port of group 2"), { target: { value: "3" } });
    fireEvent.change(card.getByLabelText("Destination port of group 2"), { target: { value: "2" } });
    fireEvent.change(card.getByLabelText("Direction of group 2"), { target: { value: "one" } });
    fireEvent.click(card.getByRole("button", { name: "Save groups" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/port-groups")[0]?.body).toEqual({
        groups: [
          { name: "Ports 0↔1", src: 0, dst: 1, bidirectional: true },
          { name: "Uplink", src: 3, dst: 2, bidirectional: false },
        ],
      }),
    );
    expect(await screen.findByRole("region", { name: "Traffic Uplink" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Traffic Ports 2↔3" })).not.toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Reset to TRex pairs" }));
    await waitFor(() => expect(bridge.callsTo("PUT", "/port-groups")[1]?.body).toEqual({ groups: null }));
  });

  it("blocks invalid groups and shows ungrouped ports", async () => {
    const { bridge, card } = await renderFour();
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.change(card.getByLabelText("Destination port of group 1"), { target: { value: "0" } });
    expect(card.getByRole("list", { name: "Problems" })).toHaveTextContent(
      "source and destination must be different ports",
    );
    expect(card.getByRole("button", { name: "Save groups" })).toBeDisabled();
    fireEvent.click(card.getByRole("button", { name: "Cancel" }));
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.click(card.getByRole("button", { name: "Remove group Ports 2↔3" }));
    expect(card.getByText(/Not in any group: ports 2, 3/)).toBeInTheDocument();
    expect(bridge.callsTo("PUT", "/port-groups")).toHaveLength(0);
  });

  it("shows the bridge's rejection", async () => {
    const { bridge, card } = await renderFour();
    bridge.on("PUT /port-groups", apiError(422, "invalid_port_group", "port 7 does not exist"));
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.click(card.getByRole("button", { name: "Save groups" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/port 7 does not exist/);
  });
});
