// Issues #49 and #50: DHCP addresses of the TRex host per interface, the verdict per TRex port
// with "Use", and NTP servers from DHCP as choices for the time reference.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { HostNetworkView, PortInfo } from "../api/types";
import { daemonStatus, installFakeBridge, port, SERVER, serverState } from "../test/fakeBridge";
import { DEFAULT_DAEMON } from "./ServerForm";

const mine = (id: number, over: Partial<PortInfo> = {}) =>
  port(id, { acquired: true, owner: "me", ...over });

const lease = (routers: string[], ntp: string[] = []) => ({
  server: "192.0.2.5",
  routers,
  ntp_servers: ntp,
  dns: [],
  lease_time: 14400,
});

const VIEW: HostNetworkView = {
  network: {
    available: true,
    error: null,
    hostname: "trex-01",
    collected_at: 1_700_000_000,
    stale: false,
    ntp_servers: ["192.0.2.123"],
    interfaces: [
      {
        name: "eth0",
        mac: "52:54:00:12:34:56",
        state: "UP",
        ipv4: [{ address: "192.0.2.20", prefix: 24, dynamic: true, valid_lft: 1000 }],
        gateway: "192.0.2.1",
        dhcp: lease(["192.0.2.1"], ["192.0.2.123"]),
        arp_ignore: 0,
        arp_announce: 0,
      },
      {
        name: "enp1s0f0",
        mac: "02:00:00:00:00:00",
        state: "UP",
        ipv4: [{ address: "198.51.100.11", prefix: 24, dynamic: true, valid_lft: 1000 }],
        gateway: "198.51.100.1",
        dhcp: lease(["198.51.100.1"]),
        arp_ignore: 0,
        arp_announce: 0,
      },
    ],
  },
  ports: [
    {
      port_id: 0,
      interface: "enp1s0f0",
      mac: "02:00:00:00:00:00",
      ipv4: "198.51.100.11",
      prefix: 24,
      dhcp: true,
      gateway: "198.51.100.1",
      usable: true,
      reason: "Linux keeps the DHCP lease on enp1s0f0; TRex can send with this address.",
      warnings: ["enp1s0f1 is in the same subnet: ARP flux"],
      in_use: false,
    },
    {
      port_id: 1,
      interface: null,
      mac: "02:00:00:00:00:01",
      ipv4: null,
      prefix: null,
      dhcp: false,
      gateway: null,
      usable: false,
      reason: "TRex uses this card with DPDK: Linux has no interface for it.",
      warnings: [],
      in_use: false,
    },
  ],
};

function setup(ports: PortInfo[], view: HostNetworkView = VIEW) {
  window.location.hash = "#/server";
  const bridge = installFakeBridge({
    ports,
    servers: [
      serverState({
        connected: true,
        info: SERVER,
        daemon: DEFAULT_DAEMON,
        daemon_status: daemonStatus(),
      }),
    ],
  });
  bridge.state.hostNetwork = view;
  render(<App />);
  return bridge;
}

const card = async () =>
  within(await screen.findByRole("region", { name: "Host network Lab A" }));

describe("host network from DHCP (#50)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("lists the interfaces with their DHCP data and a verdict per TRex port", async () => {
    setup([mine(0), port(1)]);
    const c = await card();
    const eth0 = await c.findByTestId("host-if-eth0");
    expect(eth0).toHaveTextContent("192.0.2.20/24");
    expect(eth0).toHaveTextContent("from 192.0.2.5 · lease 240 min");
    expect(eth0).toHaveTextContent("192.0.2.123");
    const p0 = c.getByTestId("host-ip-port-0");
    expect(p0).toHaveTextContent("✔ usable");
    expect(p0).toHaveTextContent("ARP flux");
    const p1 = c.getByTestId("host-ip-port-1");
    expect(p1).toHaveTextContent("✖ not usable");
    expect(p1).toHaveTextContent("DPDK");
    expect(within(p1).queryByRole("button")).not.toBeInTheDocument();
  });

  it("Use gives the port the host's address and the next hop", async () => {
    const bridge = setup([mine(0), port(1)]);
    const c = await card();
    const use = await c.findByRole("button", { name: "Use for port 0" });
    expect(use).toBeEnabled();
    fireEvent.change(c.getByLabelText("Next hop for port 0"), {
      target: { value: "198.51.100.254" },
    });
    fireEvent.click(use);
    await waitFor(() =>
      expect(bridge.callsTo("POST", "/ports/ipv4")[0]?.body).toEqual({
        port: 0,
        src_ipv4: "198.51.100.11",
        dst_ipv4: "198.51.100.254",
      }),
    );
    await waitFor(() => expect(bridge.callsTo("GET", "/host-network").length).toBeGreaterThan(1));
  });

  it("Use needs an acquired, idle port and a next hop", async () => {
    setup([port(0), port(1)]);
    const c = await card();
    const use = await c.findByRole("button", { name: "Use for port 0" });
    expect(use).toBeDisabled();
    expect(use).toHaveAttribute("title", "Acquire port 0 first");
  });

  it("tells how to install the helper when the host has no data", async () => {
    setup([mine(0), port(1)], {
      network: { ...VIEW.network, available: false, error: "no host network data", interfaces: [] },
      ports: [],
    });
    const c = await card();
    expect(await c.findByTestId("host-network-missing-Lab A")).toHaveTextContent(
      "no host network data",
    );
    expect(c.getByRole("link", { name: "How to install the helper" })).toHaveAttribute(
      "href",
      expect.stringContaining("Install-TRex#step-7"),
    );
  });
});

describe("NTP servers from DHCP for the time reference (#49)", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("offers each NTP server from DHCP; Use fills the NTP reference", async () => {
    window.location.hash = "#/server";
    const bridge = installFakeBridge();
    bridge.state.dhcpNtp = [
      { address: "192.0.2.123", host: "GUI server", interface: "eth0" },
      { address: "192.0.2.123", host: "Lab A", interface: "eth0" },
      { address: "192.0.2.124", host: "Lab A", interface: "eth1" },
    ];
    render(<App />);
    const t = within(await screen.findByRole("region", { name: "Time reference" }));
    const choices = within(await t.findByRole("group", { name: "NTP servers from DHCP" }));
    const use = await choices.findByRole("button", { name: /^Use 192\.0\.2\.123/ });
    expect(use).toHaveTextContent("(GUI server, eth0; Lab A, eth0)");
    fireEvent.click(use);
    expect(t.getByLabelText("Source")).toHaveValue("ntp");
    expect(t.getByLabelText("NTP server")).toHaveValue("192.0.2.123");
    expect(choices.getByRole("button", { name: /192\.0\.2\.123 \(selected\)/ })).toBeDisabled();
    fireEvent.click(t.getByRole("button", { name: "Save and check" }));
    await waitFor(() =>
      expect(bridge.callsTo("PUT", "/timeref")[0]?.body).toMatchObject({
        source: "ntp",
        ntp_server: "192.0.2.123",
      }),
    );
  });

  it("says when DHCP gives no NTP server", async () => {
    window.location.hash = "#/server";
    installFakeBridge();
    render(<App />);
    expect(await screen.findByTestId("dhcp-ntp-none")).toHaveTextContent("option 42");
  });
});
