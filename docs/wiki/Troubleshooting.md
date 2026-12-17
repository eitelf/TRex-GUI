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
5. On DPDK ports (for example `net_e1000_igb`, `net_ixgbe`), TRex must run in software mode
   (`--software`). Without it, TRex refuses the filtered service mode that the neighbor
   function needs. The neighbor switch of the port is off and disabled, and the neighbor
   field shows *not available*. Put the mouse pointer on the ⓘ mark (or move the keyboard
   focus to it) to see the details. Do these steps:
   1. Edit the server and turn on **Software mode (--software, any NIC)**.
   2. Stop TRex and start it again (all traffic stops).

   Software mode sends all received frames through the CPU, so the maximum packet rate is
   lower. Linux interface (af_packet) ports always run in software mode.

> **NOTE:** `tcpdump` sets the interface to promiscuous mode. Thus `tcpdump` can show LLDP
> and CDP frames that TRex does not get.

## The traffic rate is lower than expected

- *Linux interface (af_packet)* ports go through the kernel. Expect much lower rates than
  with *NIC (DPDK)* ports.
- Examine the path between the TRex ports. A slower link between two switches limits the
  rate (example: two 10G TRex ports on two switches with a 1G connection between them).
- Give more cores to each port pair (step *CPU* of the TRex config).

## High RX drop rate on a QLogic card (qlcnic): unicast frames do not arrive

### Symptoms

- Telemetry shows a high RX drop rate and errors that increase quickly on one or two ports.
  The TX side and the switch counters are correct.
- LLDP/CDP neighbors and ARP operate. Only unicast frames are lost.
- The card is a QLogic converged network adapter with the Linux driver `qlcnic` (example:
  QLE8362, ISP8324). The ports are *Linux interface (af_packet)* ports.

### Examine the host

1. Make sure that the counter `ctx_rx_pkts_dropped_wo_rds` increases while traffic runs:

   ```bash
   sudo ethtool -S <interface> | grep -E "mac_rx_frames|^ *rx_pkts|dropped_wo_rds"
   ```

   If `mac_rx_frames` increases, but `rx_pkts` does not and `dropped_wo_rds` increases by the
   same quantity, the card gets the frames but drops them.
2. Find the RX context that the driver got for each port:

   ```bash
   sudo dmesg | grep "Rx Context"
   ```

   Correct: the context number is the same as the PCI function number of the port
   (`0000:82:00.0` has `Rx Context[0]`, `0000:82:00.1` has `Rx Context[1]`).
   Incorrect: a different number, for example `Rx Context[16]` and `Rx Context[17]`.

### Cause

At boot, the `qlcnic` driver sometimes gets an incorrect RX context (for example 16 and 17).
The firmware of the card sends unicast frames to the default contexts 0 and 1. These
contexts have no receive buffers, thus the card drops all unicast frames
(`dropped_wo_rds` = dropped without receive descriptors). Broadcast frames (ARP) and the
multicast frames of LLDP and CDP go to the context of the driver. Thus these frames arrive,
and the problem is not easy to see.

The problem does not depend on the traffic rate. It also occurs in promiscuous mode.

These changes do **not** solve the problem: `iommu=pt`, fewer RX queues
(`ethtool -L <interface> rx 1`), no LRO, no RX checksum offload, and no `qla2xxx`/`qla4xxx`
(FCoE/iSCSI) drivers.

### Quick workaround (until the next reboot)

1. In the GUI, click **Stop TRex**. TRex must not use the ports during this step.
2. On the TRex host, load the driver again:

   ```bash
   sudo modprobe -r qlcnic && sleep 2 && sudo modprobe qlcnic
   ```

   > **CAUTION:** This step stops all interfaces of the `qlcnic` driver for some seconds. Do
   > not do this step if the management interface of the host uses `qlcnic`.
3. Make sure that `dmesg | grep "Rx Context"` shows the correct numbers (step 2 of
   *Examine the host*).
4. Start TRex in the GUI again.

### Permanent solution: load the driver again at boot when necessary

1. Find the PCI addresses of the ports: `ethtool -i <interface> | grep bus-info`.
2. Make the file `/usr/local/sbin/qlcnic-rx-fix`. Put your PCI addresses in `PCI`:

   ```sh
   #!/bin/sh
   # Load qlcnic again when the RX context of a port is not equal to its PCI function
   # number. Then the firmware drops all unicast frames (ctx_rx_pkts_dropped_wo_rds).
   PCI="0000:82:00.0 0000:82:00.1"
   ok() {
     for p in $PCI; do
       f=${p##*.}
       c=$(journalctl -k -b 0 -o cat | grep "qlcnic $p: Rx Context\[" | tail -1 |
           sed 's/.*Rx Context\[\([0-9]*\)\].*/\1/')
       [ -n "$c" ] || return 2
       [ "$c" = "$f" ] || return 1
     done
   }
   for t in 1 2 3; do
     w=0; while ok; r=$?; [ $r -eq 2 ] && [ $w -lt 60 ]; do sleep 1; w=$((w+1)); done
     [ $r -eq 0 ] && { echo "qlcnic RX contexts OK"; exit 0; }
     echo "qlcnic RX context incorrect (try $t): load the driver again"
     modprobe -r qlcnic; sleep 2; modprobe qlcnic; sleep 5
   done
   ok || { echo "qlcnic RX contexts still incorrect"; exit 1; }
   ```

3. Make the file `/etc/systemd/system/qlcnic-rx-fix.service`:

   ```ini
   [Unit]
   Description=Load qlcnic again when its RX contexts are incorrect (unicast RX drops)
   After=NetworkManager.service network.target
   Before=trex-daemon.service

   [Service]
   Type=oneshot
   ExecStart=/usr/local/sbin/qlcnic-rx-fix
   RemainAfterExit=yes

   [Install]
   WantedBy=multi-user.target
   ```

4. Enable the service:

   ```bash
   sudo chmod 755 /usr/local/sbin/qlcnic-rx-fix
   sudo systemctl daemon-reload
   sudo systemctl enable --now qlcnic-rx-fix.service
   ```

5. Reboot the host. Then make sure that the service operated correctly:

   ```bash
   journalctl -b -u qlcnic-rx-fix -o cat
   sudo dmesg | grep "Rx Context"
   ```

   Example of a boot with the problem: the service shows *RX context incorrect (try 1)* and
   then *qlcnic RX contexts OK*. `dmesg` shows contexts 16/17 and then contexts 0/1.

### Make sure that the problem is solved

1. Start TRex and the traffic in the GUI.
2. On the Telemetry page, the RX drop rate and the errors must stay at approximately 0.
3. On the host, `ctx_rx_pkts_dropped_wo_rds` must not increase.

## The host network (DHCP) shows no data

The card *Host network (DHCP)* on the **Server** page shows *no host network data on the
host*, or the data is old.

1. Make sure that the helper is installed on the TRex host and that its timer runs:
   `systemctl is-active trex-host-netinfo.timer`. If not, refer to
   [Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper).
2. Make sure that the helper finds the interfaces: `sudo trex-host-netinfo --print`.
3. Make sure that the file is in the files folder of the TRex daemon:
   `sudo ls -l /tmp/trex_files/host_netinfo.json`. The daemon reads only from this folder.
   A reboot clears `/tmp`. The timer writes the file again after 15 s.
4. Click **Refresh** on the card.

If the TRex ports show *✖ not usable*, read the reason in the table:

- *TRex uses this card with DPDK*: the host cannot keep a DHCP lease on a DPDK port. Use a
  *Linux interface (af_packet)* port, or set the address in the TRex config.
- *has no IPv4 address on the host*: Linux has no DHCP lease on the interface. Make sure that
  the interface has a DHCP connection (for example in NetworkManager) and that a DHCP server
  answers in the VLAN of the port.

The warning *ARP flux* tells that two interfaces of the host are in the same subnet. Set
`arp_ignore=1` and `arp_announce=2`
([Install TRex, step 7](Install-TRex#use-the-dhcp-address-of-a-test-port-for-traffic)).

## The time reference shows no NTP servers from DHCP

The *Time reference* card shows *NTP servers from DHCP: none*.

1. Make sure that the DHCP server sends option 42 (NTP servers) in the scope of the host.
   On the host, NetworkManager shows the option: `nmcli -f DHCP4 device show <interface> |
   grep ntp`. If only `requested_ntp_servers = 1` shows, the DHCP server does not send it.
2. Make sure that the helper runs on the hosts (refer to the section above). For the GUI
   host, the GUI reads `/run/trex-host-netinfo.json`.

## A change of the TRex config has no effect

TRex reads its config only when it starts. **Save** keeps the config in the GUI, but the
running TRex continues with its old config.

1. On the **Server** page, find the notice *▲ Config changed: restart TRex to apply* in the
   **TRex** column.
2. Click **Restart TRex** and confirm. All traffic stops, and all sessions on TRex end.

Refer to [User guide: Apply a change while TRex runs](User-Guide#apply-a-change-while-trex-runs).
