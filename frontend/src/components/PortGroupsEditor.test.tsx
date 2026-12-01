// Issues #21, #23: port groups of one or more source -> destination pairs, stored per server.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { PortGroup } from "../api/types";
import {
  groupDirections,
  groupProblems,
  pairs,
  pairsText,
  roleOf,
  txPorts,
  ungroupedPorts,
} from "../lib/portGroups";
import { apiError, installFakeBridge, port, SERVER, serverState } from "../test/fakeBridge";

const FOUR = { ...SERVER, port_count: 4 };
const g = (name: string, src: number[], dst: number[], bidirectional = true): PortGroup => ({
  name,
  src,
  dst,
  bidirectional,
});

async function renderFour(groups: PortGroup[] | null = null) {
  const bridge = installFakeBridge({
    ports: [port(0), port(1), port(2), port(3)],
    servers: [serverState({ connected: true, info: FOUR, port_groups: groups })],
  });
  render(<App />);
  const card = within(await screen.findByRole("region", { name: "Port groups" }));
  return { bridge, card };
}

describe("port groups (#21, #23)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("pair helpers: src[i] pairs with dst[i]", () => {
    const all = g("All", [0, 3], [1, 2]);
    expect(pairs(all)).toEqual([
      [0, 1],
      [3, 2],
    ]);
    expect(pairsText(all)).toBe("0 → 1, 3 → 2");
    expect(txPorts(all)).toEqual([0, 3, 1, 2]);
    expect(txPorts({ ...all, bidirectional: false })).toEqual([0, 3]);
    expect(groupDirections(all)).toEqual({ 0: 0, 3: 0, 1: 1, 2: 1 });
    expect(roleOf([all], 2)).toEqual({ group: all, role: "destination", partner: 3 });
    expect(roleOf([all], 7)).toBeNull();
  });

  it("validation: never a group without source/destination or with uneven counts", () => {
    const ids = [0, 1, 2, 3];
    expect(groupProblems([g("A", [0], [1]), g("B", [2], [3])], ids)).toEqual([]);
    expect(groupProblems([g("A", [0, 2], [1, 3])], ids)).toEqual([]);
    expect(groupProblems([g("A", [0], [0])], ids)).toContain(
      '"A": source and destination must be different ports.',
    );
    expect(groupProblems([g("A", [], [1])], ids)).toContain(
      '"A": needs at least one source and one destination port.',
    );
    expect(groupProblems([g("A", [0, 2], [1])], ids)).toContain(
      '"A": needs as many destination ports as source ports.',
    );
    expect(groupProblems([g("A", [0], [1]), g("a", [1], [2])], ids)).toEqual([
      'Duplicate group name "a".',
      'Port 1 is in "A" and "a"; a port can be in one group only.',
    ]);
    expect(groupProblems([g(" ", [0], [5])], [0, 1])).toEqual([
      "Every group needs a name.",
      '"(unnamed)": port 5 does not exist.',
    ]);
    expect(ungroupedPorts([0, 1, 2], [g("A", [0], [1])])).toEqual([2]);
  });

  it("lists groups with source/destination ports and shows each port's role", async () => {
    const { card } = await renderFour();
    expect(card.getByText(/Using TRex's default pairs/)).toBeInTheDocument();
    const cells = within(card.getByTestId("group-Ports 0↔1"))
      .getAllByRole("cell")
      .map((c) => c.textContent);
    expect(cells.slice(0, 5)).toEqual(["Ports 0↔1", "0", "1", "0 → 1", "Both directions"]);
    expect(screen.getByRole("region", { name: "Traffic Ports 0↔1" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Traffic Ports 2↔3" })).toBeInTheDocument();
    // group and role are separate columns (#25)
    expect(screen.getByTestId("group-of-0")).toHaveTextContent("Ports 0↔1");
    expect(screen.getByTestId("role-0")).toHaveTextContent("Source → 1");
    expect(screen.getByTestId("group-of-3")).toHaveTextContent("Ports 2↔3");
    expect(screen.getByTestId("role-3")).toHaveTextContent("Destination ← 2");
  });

  it("maps several ports into one group (pairs by order) and saves it per server", async () => {
    const { bridge, card } = await renderFour();
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.click(card.getByRole("button", { name: "Remove group Ports 2↔3" }));
    // ports 2 and 3 are free again: add them as a second pair of group 1, reversed
    fireEvent.click(card.getByRole("button", { name: "Add pair to group 1" }));
    fireEvent.change(card.getByLabelText("Source port of group 1 pair 2"), {
      target: { value: "3" },
    });
    fireEvent.change(card.getByLabelText("Destination port of group 1 pair 2"), {
      target: { value: "2" },
    });
    fireEvent.change(card.getByLabelText("Name of group 1"), { target: { value: "All" } });
    fireEvent.change(card.getByLabelText("Direction of group 1"), { target: { value: "one" } });
    fireEvent.click(card.getByRole("button", { name: "Save groups" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/port-groups")[0]?.body).toEqual({
        groups: [{ name: "All", src: [0, 3], dst: [1, 2], bidirectional: false }],
      }),
    );
    const traffic = await screen.findByRole("region", { name: "Traffic All" });
    expect(within(traffic).getByTestId("group-summary-All")).toHaveTextContent(
      "Source 0, 3 → destination 1, 2 (pairs 0 → 1, 3 → 2) · one direction",
    );
    expect(screen.getByTestId("group-of-3")).toHaveTextContent("All");
    expect(screen.getByTestId("role-3")).toHaveTextContent("Source → 2");
    fireEvent.click(card.getByRole("button", { name: "Reset to TRex pairs" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/port-groups")[1]?.body).toEqual({ groups: null }),
    );
  });

  it("the last pair of a group can't be removed; invalid groups can't be saved", async () => {
    const { bridge, card } = await renderFour();
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    expect(card.getByRole("button", { name: "Remove pair 1 of group 1" })).toBeDisabled();
    expect(card.getByRole("button", { name: "Add pair to group 1" })).toBeDisabled(); // no free ports
    fireEvent.change(card.getByLabelText("Destination port of group 1 pair 1"), {
      target: { value: "0" },
    });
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

  it("a multi-pair group loads and starts on all its ports", async () => {
    const mine = (id: number) => port(id, { acquired: true, owner: "me" });
    const bridge = installFakeBridge({
      ports: [mine(0), mine(1), mine(2), mine(3)],
      servers: [
        serverState({ connected: true, info: FOUR, port_groups: [g("All", [0, 2], [1, 3])] }),
      ],
    });
    render(<App />);
    const p = within(await screen.findByRole("region", { name: "Traffic All" }));
    fireEvent.change(p.getByLabelText(/Profile file/), { target: { value: "/p/udp.py" } });
    fireEvent.click(p.getByRole("button", { name: "Load profile" }));
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/traffic/profile")[0]?.body).toMatchObject({
        ports: [0, 2, 1, 3],
        directions: { 0: 0, 2: 0, 1: 1, 3: 1 },
      }),
    );
  });

  it("renames a group directly in the list (#27)", async () => {
    const { bridge, card } = await renderFour();
    fireEvent.click(card.getByRole("button", { name: "Rename group Ports 2\u21943" }));
    const input = card.getByLabelText("New name for group Ports 2\u21943");
    fireEvent.change(input, { target: { value: "ports 0↔1" } }); // clashes (case-insensitive)
    expect(card.getByRole("list", { name: "Problems" })).toHaveTextContent("Duplicate group name");
    fireEvent.change(input, { target: { value: "Uplink" } });
    fireEvent.click(card.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/port-groups")[0]?.body).toEqual({
        groups: [g("Ports 0\u21941", [0], [1]), g("Uplink", [2], [3])],
      }),
    );
    expect(await screen.findByRole("region", { name: "Traffic Uplink" })).toBeInTheDocument();
  });

  it("shows the bridge's rejection", async () => {
    const { bridge, card } = await renderFour();
    bridge.on("PUT /port-groups", apiError(422, "invalid_port_group", "port 7 does not exist"));
    fireEvent.click(card.getByRole("button", { name: "Edit groups" }));
    fireEvent.click(card.getByRole("button", { name: "Save groups" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/port 7 does not exist/);
  });
});
