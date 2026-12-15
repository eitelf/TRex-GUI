# Install TRex

Do these steps on each TRex host. When you complete them, the GUI can start, stop and
control TRex on the host. You do not have to log in to the host again.

These instructions are tested with TRex v3.08 on Ubuntu 24.04 (Cisco UCS C220 M3, QLogic
QLE8362 and Intel I350 network cards).

## Requirements

- An **x86_64** host. TRex does not operate on ARM.
- Linux with systemd, for example Ubuntu 22.04 or 24.04. You must have root permissions.
- One network card for the management connection. TRex does not use this card.
- An even number of **test ports** (2, 4, …). TRex uses the ports in pairs.

TRex can use a test port in two ways:

| Type | Speed | Cards |
|---|---|---|
| *NIC (DPDK)* | Full rate | The cards that DPDK supports, for example Intel X710, E810, 82599, Mellanox ConnectX. |
| *Linux interface (af_packet)* | Much lower (the kernel sends and receives) | All cards, also virtual interfaces. |

You select the type for each port later in the GUI. The GUI shows which cards DPDK supports.

> **CAUTION:** Use only transceivers (SFP, SFP+, QSFP) that the network card supports. If the
> card does not support a transceiver, the link stays down. Example: the QLogic QLE8362 (10G)
> does not support 1000BASE-T copper SFPs. With a 10G DAC cable, the link comes up. Refer to
> [Troubleshooting](Troubleshooting#a-test-port-has-no-link).

## Step 1. Install the packages

```sh
sudo apt update
sudo apt install -y python3 curl ca-certificates pciutils
```

## Step 2. Download and extract TRex

Get the latest release number from <https://trex-tgn.cisco.com/trex/release/>. The GUI is
tested with v3.08.

```sh
sudo mkdir -p /opt/trex && cd /opt/trex
sudo curl -fLO https://trex-tgn.cisco.com/trex/release/v3.08.tar.gz
sudo tar -xzf v3.08.tar.gz && sudo rm v3.08.tar.gz
```

The release is now in `/opt/trex/v3.08`. If you use a different version, change the path in
all the steps that follow.

## Step 3. Install the TRex daemon as a service

The TRex daemon `trex_daemon_server` is part of the TRex release. The GUI uses it to start and
stop TRex, to read the network cards of the host and to send the TRex config. The daemon uses
JSON-RPC on TCP port 8090. It runs as root because TRex must have root permissions.

```sh
sudo tee /etc/systemd/system/trex-daemon.service >/dev/null <<'UNIT'
[Unit]
Description=TRex daemon (starts and stops TRex for the TRex GUI)
After=network-online.target

[Service]
WorkingDirectory=/opt/trex/v3.08
ExecStartPre=/bin/mkdir -p /var/log/trex
ExecStart=/opt/trex/v3.08/trex_daemon_server start-live
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload && sudo systemctl enable --now trex-daemon
systemctl is-active trex-daemon        # the result must be "active"
```

## Step 4. Open the firewall for the GUI server only

The GUI server connects to these TCP ports on the TRex host:

| Port | Function |
|---|---|
| 4501 | TRex RPC (commands) |
| 4500 | TRex async (counters and events) |
| 8090 | TRex daemon |

> **WARNING:** The TRex ports and the daemon have no authentication. Open these ports only
> for the GUI server.

Example with ufw. Replace `192.0.2.10` with the address of the GUI server:

```sh
sudo ufw allow from 192.0.2.10 to any port 4500,4501,8090 proto tcp
```

If the GUI server runs on the TRex host, this step is not necessary.

## Step 5. Connect the test ports

1. Connect the test ports to the device under test (DUT) or to the switch.
2. Make sure that the links are up: `ip -br link`. A port without a link shows `NO-CARRIER`
   or `DOWN`.

> **NOTE:** Usually you do not set an IP address on the test ports in Linux. TRex uses the
> addresses of the TRex config. On *Linux interface (af_packet)* ports, Linux can also keep a
> DHCP lease on the test port (for example with NetworkManager). Then TRex can send with this
> address, and the switches and Catalyst Center see a DHCP client. Refer to step 7.

## Step 6. Make the TRex config

TRex reads its ports, addresses and CPU cores from `/etc/trex_cfg.yaml`. Without a config,
TRex does not start. You do not have to make this file on the host: the GUI makes the config
and sends it to the host at each start of TRex (D-038). Refer to [First steps](First-Steps).

If you want to make the file on the host, use the tool of TRex:
`cd /opt/trex/v3.08 && sudo ./dpdk_setup_ports.py -i`.

> **WARNING:** Do not give the management card to TRex. TRex takes the card away from Linux,
> and you lose the connection to the host.

## Step 7 (optional). Install the host network helper

The TRex daemon cannot tell the GUI the IP addresses of the host. The helper
`trex-host-netinfo` writes the addresses and the DHCP leases of the host every 30 s (#49, #50,
D-043). The GUI reads them through the daemon. Then the GUI shows:

- On the **Server** page, *Host network (DHCP)*: the IP address of each interface, the DHCP
  server, the gateway and the NTP servers from DHCP. For each TRex port, the GUI tells if TRex
  can send with the host's address of this interface, and it can set the port to this address.
- In the *Time reference*: the NTP servers from DHCP, as choices.

The helper is part of the GUI source (`deploy/linux`). It uses only Python 3. It reads the
data with `ip`, `nmcli` (NetworkManager), the lease files of systemd-networkd or of dhclient.
It changes nothing on the host. Copy the three files from the GUI source to the TRex host
(here from `/opt/trex-gui/src` on the GUI server), then do these commands on the TRex host:

```sh
sudo install -m 755 trex-host-netinfo /usr/local/sbin/trex-host-netinfo
sudo install -m 644 trex-host-netinfo.service trex-host-netinfo.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now trex-host-netinfo.timer
sudo /usr/local/sbin/trex-host-netinfo --print | head -20   # make sure that it shows the interfaces
```

The helper writes `/tmp/trex_files/host_netinfo.json` (the files folder of the TRex daemon)
and `/run/trex-host-netinfo.json`.

### Use the DHCP address of a test port for traffic

1. On the TRex host, let Linux get a DHCP lease on the test port (af_packet ports only).
   With NetworkManager, a connection with *IPv4: automatic (DHCP)* on the interface does this.
2. If two or more interfaces of the host are in the same subnet, stop *ARP flux*. Without
   these settings, Linux can answer ARP for the address of one port on a different port:

   ```sh
   printf '%s\n' 'net.ipv4.conf.all.arp_ignore = 1' 'net.ipv4.conf.all.arp_announce = 2' |
     sudo tee /etc/sysctl.d/90-trex-arp.conf
   sudo sysctl --system
   ```

3. In the GUI, on the **Server** page, acquire the port and click **Use for port N** in
   *Host network (DHCP)*. Refer to [User guide](User-Guide#host-network-dhcp).

> **NOTE:** Linux also gets the packets that are sent to this address and answers them (for
> example *ICMP port unreachable* for UDP). The streams of a profile keep their own IP
> addresses. To send from the DHCP address, the profile must use it (for example as a
> tunable).

> **CAUTION:** A *NIC (DPDK)* port cannot use the DHCP address of the host. When TRex starts,
> Linux loses the interface and cannot renew the lease.

## Next step

[Install the GUI server](Install-GUI-Server).

## Update TRex

1. Do steps 2 and 3 with the new version number.
2. In the GUI, edit the server entries of this host. Make sure that the TRex client path of
   the GUI server is correct (`TREX_CLIENT_PATH`).
3. Do `sudo systemctl restart trex-daemon`.
