# Troubleshooting

## The GUI shows "TRex daemon not reachable"

1. On the TRex host, make sure that the daemon runs: `systemctl is-active trex-daemon`. If
   not, refer to [Install TRex, step 3](Install-TRex#step-3-install-the-trex-daemon-as-a-service).
2. Make sure that the GUI server can open TCP port 8090 on the TRex host:
   `nc -zv <TRex host> 8090`. If not, examine the firewall
   ([Install TRex, step 4](Install-TRex#step-4-open-the-firewall-for-the-gui-server-only)).
3. Make sure that the server entry has the correct daemon port (default 8090).

If the daemon replies with an error, the GUI shows *The TRex daemon reported an error* and
the reason, not *not reachable*. Click **TRex log** for more data.

## TRex does not start: no platform config

The message *No TRex config on the host* or *Platform config file "/etc/trex_cfg.yaml" does not exist* tells that the host
has no TRex config. The GUI opens the guided setup. Make the config in the GUI. Refer to
[First steps, step 2](First-Steps#step-2-make-the-trex-config).

## TRex does not start: other causes

1. On the Server page, click **TRex log**. The log shows the output of TRex.
2. Usual causes:
   - A different TRex runs on the host. Stop it with **Stop TRex**.
   - The config uses a card that Linux uses, or a PCI address that does not exist. Examine
     the *Interfaces* step of the TRex config.
   - DPDK does not support the card. Use the type *Linux interface (af_packet)* for this
     port.

## A test port has no link

1. On the TRex host, do `ip -br link`. A port without a link shows `NO-CARRIER` or `DOWN`.
2. Examine the transceiver. The card must support it. To read the transceiver data, use
   `sudo ethtool -m <interface>`. Some cards (for example QLogic CNAs) show the data only in
   their FCoE function: `/sys/bus/pci/devices/<PCI address of the FCoE function>/host*/sfp`.
3. Make sure that the speed is the same on the two sides. Example: a 10G card does not
   operate with a 1000BASE-T copper SFP. Use a 10G DAC cable or 10G optics.
4. On the switch, make sure that the port is not disabled (`err-disabled`, `shutdown`).

## The switch counters do not change while traffic runs

TRex sends the traffic through other ports than you think. Examine these items:

1. On the Server page, the **TRex** column shows the source of the config (*Config: GUI* or
   *Config: host file*). Open **TRex config** and examine the *Interfaces* step.
2. If TRex was started outside the GUI (for example after a reboot, by a script), it uses
   `/etc/trex_cfg.yaml`, not the config of the GUI. Click **Stop TRex** and start TRex in the
   GUI again.
3. On the Telemetry page, compare the counters of the TRex ports with the counters of the
   switch ports.

## No LLDP/CDP neighbors

1. Make sure that the port is acquired by this GUI. The neighbor function operates only on
   ports that this GUI owns.
2. Wait at least 60 s. Switches usually send LLDP and CDP every 30 s or 60 s.
3. Make sure that LLDP or CDP is on at the switch (Cisco IOS XE: `lldp run`, `cdp run`, and
   no `no lldp receive`/`no cdp enable` on the interface).
4. On *Linux interface (af_packet)* ports, the GUI sets the Linux interface to promiscuous
   mode while the neighbor switch is on (D-039). Make sure that the interface shows
   `PROMISC`: `ip link show <interface>`. If the port shows a note *cannot set promiscuous
   mode*, do `sudo ip link set dev <interface> promisc on` on the host.

> **NOTE:** `tcpdump` sets the interface to promiscuous mode. Thus `tcpdump` can show LLDP
> and CDP frames that TRex does not get.

## The traffic rate is lower than expected

- *Linux interface (af_packet)* ports go through the kernel. Expect much lower rates than
  with *NIC (DPDK)* ports.
- Examine the path between the TRex ports. A slower link between two switches limits the
  rate (example: two 10G TRex ports on two switches with a 1G connection between them).
- Give more cores to each port pair (step *CPU* of the TRex config).
