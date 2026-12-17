// Issues #25 and #26: manual port names and LLDP/CDP discovery in the ports table.
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { NeighborInfo, PortInfo } from "../api/types";
import {
  installFakeBridge,
  port,
  SERVER,
  serverState,
} from "../test/fakeBridge";
import { neighborText } from "./PortsPanel";

const mine = (id: number, o: Partial<PortInfo> = {}) =>
  port(id, { acquired: true, owner: "me", ...o });

function nbr(over: Partial<NeighborInfo> = {}): NeighborInfo {
  return {
    protocol: "LLDP",
    chassis_id: "00:11:22:33:aa:bb",
    port_id: "Gi1/0/12",
    port_description: "uplink to TRex",
    system_name: "sw-core-1",
    system_description: "Cisco IOS XE",
    platform: null,
    management_address: "192.168.1.2",
    capabilities: ["bridge", "router"],
    ttl: 120,
    last_seen: 1_700_000_000,
    ...over,
  };
}

async function renderWith(opts: Parameters<typeof installFakeBridge>[0] = {}) {
  const bridge = installFakeBridge({
    connected: true,
    ports: [mine(0), mine(1)],
    ...opts,
  });
  render(<App />);
  await screen.findByTestId("state-0");
  return bridge;
}

describe("port names and LLDP/CDP (#25, #26)", () => {
  beforeEach(() => {
    localStorage.clear();
    window.location.hash = "#/traffic";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("names a port; the name shows in the ports table, groups and traffic cards", async () => {
    const bridge = await renderWith();
    fireEvent.click(screen.getByRole("button", { name: "Rename port 1" }));
    fireEvent.change(screen.getByLabelText("Name of port 1"), {
      target: { value: " to DUT eth1 " },
    });
    fireEvent.click(
      within(screen.getByRole("table", { name: "Port list" })).getByRole(
        "button",
        {
          name: "Save",
        },
      ),
    );
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/ports/1/settings")[0]?.body).toEqual({
        name: "to DUT eth1",
      }),
    );
    expect(await screen.findByTestId("port-name-1")).toHaveTextContent(
      "to DUT eth1",
    );
    expect(
      screen.getByTestId("group-summary-Ports 0\u21941"),
    ).toHaveTextContent("destination 1 (to DUT eth1)");
    const groups = within(screen.getByRole("region", { name: "Port groups" }));
    expect(groups.getByTestId("group-Ports 0\u21941")).toHaveTextContent(
      "1 (to DUT eth1)",
    );
    // clearing the name
    fireEvent.click(screen.getByRole("button", { name: "Rename port 1" }));
    fireEvent.change(screen.getByLabelText("Name of port 1"), {
      target: { value: "" },
    });
    fireEvent.submit(screen.getByLabelText("Name of port 1"));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/ports/1/settings")[1]?.body).toEqual({
        name: null,
      }),
    );
  });

  it("switches discovery per port and shows neighbors and why it is not running", async () => {
    const bridge = await renderWith({
      servers: [serverState({ connected: true, info: SERVER })],
      ports: [
        mine(0),
        port(1, {
          discovery: true,
          discovery_note: "acquire the port to run discovery",
        }),
      ],
    });
    expect(screen.getByTestId("neighbor-1")).toHaveTextContent(
      "acquire the port to run discovery",
    );
    // #52: no neighbor list while discovery runs nowhere
    expect(
      screen.queryByRole("table", { name: "LLDP/CDP neighbors" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("LLDP/CDP discovery on port 0"));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/ports/0/settings")[0]?.body).toEqual({
        discovery: true,
      }),
    );
    // the bridge reports neighbors on the next ports update
    bridge.ws()!.push({
      type: "ports",
      data: [
        {
          ...mine(0),
          discovery: true,
          discovery_active: true,
          neighbors: [
            nbr(),
            nbr({
              protocol: "CDP",
              platform: "cisco C9300",
              management_address: null,
            }),
          ],
        },
        port(1, {
          discovery: true,
          discovery_note: "acquire the port to run discovery",
        }),
      ],
    });
    await waitFor(() =>
      expect(screen.getByTestId("neighbor-0")).toHaveTextContent(
        "sw-core-1 · Gi1/0/12 LLDPCDP",
      ),
    );
    const table = within(
      screen.getByRole("table", { name: "LLDP/CDP neighbors" }),
    );
    expect(table.getByTestId("nbr-0-LLDP")).toHaveTextContent(
      /sw-core-1.*Gi1\/0\/12.*uplink to TRex.*192\.168\.1\.2.*bridge, router.*Cisco IOS XE/,
    );
    expect(table.getByTestId("nbr-0-CDP")).toHaveTextContent("cisco C9300");
    expect(
      table.getByText("acquire the port to run discovery"),
    ).toBeInTheDocument();
  });

  it("DPDK port without software mode: switch off and disabled, 'not available' with a tooltip, no neighbor list (#52)", async () => {
    const hint =
      'LLDP/CDP is not available on this DPDK port ... turn on "Software mode"';
    const dpdk = {
      discovery: false,
      discovery_available: false,
      discovery_note: "not available",
      discovery_hint: hint,
    };
    const bridge = await renderWith({
      servers: [serverState({ connected: true, info: SERVER })],
      ports: [mine(0, dpdk), port(1, dpdk)], // owned or not: the same
    });
    for (const id of [0, 1]) {
      const cell = screen.getByTestId(`neighbor-${id}`);
      expect(cell).toHaveTextContent("not available");
      expect(cell).not.toHaveTextContent("acquire the port");
      const box = screen.getByLabelText(`LLDP/CDP discovery on port ${id}`);
      expect(box).not.toBeChecked();
      expect(box).toBeDisabled();
    }
    const tip = screen.getByTestId("neighbor-hint-0");
    expect(tip).toHaveAttribute("data-tip", hint);
    expect(tip).toHaveAccessibleName(hint);
    expect(tip).toHaveAttribute("tabindex", "0"); // reachable with the keyboard
    // no second (native) tooltip on the label
    expect(
      screen.getByTestId("neighbor-0").querySelector("label"),
    ).not.toHaveAttribute("title");
    // a click on the mark changes nothing
    fireEvent.click(tip);
    expect(bridge.callsTo("PUT", "/ports/0/settings")).toHaveLength(0);
    // discovery is possible nowhere: no neighbor list
    expect(
      screen.queryByRole("table", { name: "LLDP/CDP neighbors" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Neighbors (LLDP/CDP)")).not.toBeInTheDocument();
  });

  it("neighborText", () => {
    expect(neighborText(nbr())).toBe("sw-core-1 · Gi1/0/12");
    expect(
      neighborText(
        nbr({ system_name: null, port_id: null, port_description: null }),
      ),
    ).toBe("00:11:22:33:aa:bb");
  });
});
