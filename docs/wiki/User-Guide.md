# User guide

This page describes all functions of the GUI. To install the GUI, refer to
[Install TRex](Install-TRex) and [Install the GUI server](Install-GUI-Server). For a short
introduction, refer to [First steps](First-Steps).

## Pages

The UI has five pages:

- **Server:** the server database, the connection, the server data, the time reference and
  the host network (DHCP).
- **Traffic Profile:** the ports, the port groups, the profile library, and the start and
  stop of each group.
- **Telemetry:** separate cards for these data:
  - the server totals;
  - the rates over time, with one line in a different color for each port;
  - the port counters, in small TX/RX tables;
  - the pg_id statistics of each stream.
- **Logs:** the events and the errors.
- **Reports:** the PDF test reports.

You can bookmark each page, for example `http://<host>/#/traffic`.

At the right end of the top bar:

- **API docs** opens the REST API documentation of the GUI server (Swagger UI,
  `/api/docs`) in a new tab (#47).
- **Theme** selects the light or the dark theme, or the theme of the system.

## Servers and the dashboard

The **Server** page has a database of TRex servers. Each entry has a name, an address, ports,
a user and the time of the last connection. You can add, edit and delete entries. Before the
GUI deletes an entry, it asks you. You can connect to more than one server at the same time.

The GUI server keeps the list in `servers.json` in the data directory. Thus all users of this
GUI see the same servers.

By default, each page shows **one server**. Select this server in the header. To show more
servers side by side, select **Multiple servers** (D-019).

## Export and import the server list

To copy the server list to a different GUI, use these buttons on the Server page:

- *Export YAML* and *Export JSON* download the list. The list contains the addresses, the
  ports, the user, the daemon settings (with the TRex config), the port groups and the port
  names. It does not contain the IDs.
- *Import…* reads a YAML or JSON file of this type into this GUI.

The import merges the entries by name. It updates the entries with a known name and adds the
entries with a new name. It does not delete entries. If one entry is not valid, the import
changes nothing. The error message gives the name of that entry (D-030).

The API has the same functions: `GET /api/servers/export?format=yaml`, and
`POST /api/servers/import` with the file as the body. Example:

```yaml
format: trex-gui-servers
version: 1
servers:
  - name: Lab A
    host: 10.0.0.5
    sync_port: 4501
    async_port: 4500
    username: trex-gui
    daemon: {port: 8090, mode: ASTF, cores: 2, software: false}
```

## Port groups

TRex always tests with pairs of ports. A **source** port sends the traffic and a
**destination** port receives it. Thus traffic always runs on a **port group**, not on one
port. Each server starts with the pairs of TRex (0↔1, 2↔3 and more).

To change the groups, click **Edit groups** on the Traffic Profile page:

- A group has one or more pairs (source → destination). The editor makes the pairs in the
  sequence of your list. You cannot remove the last pair of a group. Thus a group always has
  the same number of sources and destinations.
- Select **both directions** (the default) or **source → destination only**.
- A port can be in only one group.

Each group has its own traffic card and runs one profile. Thus a server with 4 or more ports
can run different profiles on different groups at the same time. The GUI loads the profile
"forward" on the sources and "reverse" on the destinations. The ports table shows the group
and the role of each port. The GUI server keeps the groups in the entry of each server
(D-021, D-022).

## Port names and neighbors (LLDP/CDP)

To give a port a name (for example "to DUT eth1"), click **Rename** in the ports table. The
GUI shows this name in all port lists. It keeps the name for each server.

To see the device that is connected to a port, set the **Neighbor (LLDP/CDP)** switch of the
port to on. The port then listens for LLDP and CDP. Every 30 s, the port also sends its port
number, its port name and the server name. The *Neighbors* table shows the data: system,
port, management address, capabilities and platform.

> **NOTE:** This function operates only on ports that this GUI owns. It uses the filtered
> service mode of TRex (D-023). Thus the test traffic continues, but the port counters also
> count the discovery frames.

When the function cannot operate on a port, the neighbor field shows the reason.

On DPDK ports, the function operates only when TRex runs in software mode. Else the switch
is off and disabled, and the field shows *not available* with an ⓘ mark. Put the mouse
pointer on the mark (or move the keyboard focus to it) to see how to make the function
operate (see [Troubleshooting](Troubleshooting)). The GUI knows the software mode from the
TRex command line of the daemon. When TRex was not started by the daemon, the GUI tries
the function one time and shows *not available* when TRex refuses it.

The *Neighbors* table is shown only when the function operates on one port or more.

This function operates on STL and ASTF servers. On ASTF, TRex sets this mode for all ports
together. Thus the mode stays on until you set the switch of the last port to off (D-026).

On a port of the type *Linux interface (af_packet)*, the kernel drops LLDP and CDP frames
before TRex gets them. Thus the GUI sets the port to promiscuous mode while the switch is on,
and sets it back to off when you set the switch to off or release the port (D-039). You do
not have to change the host.

## ASTF (Advanced Stateful)

A TRex server runs in STL mode or in ASTF mode. The GUI finds the mode when it connects. You
do not set the mode for each server. The header shows the mode.

On an ASTF server, the Traffic Profile page shows one *ASTF* card for the full server. On this
card, you can do these steps:

- Load one profile. The library then shows only ASTF profiles, for example the `astf/`
  examples of TRex.
- Start the profile with a multiplier, a duration, a latency rate and the *no close* and IPv6
  options. The multiplier is a factor for the connections per second of the profile.
- Change the rate while the traffic runs.
- Stop the traffic and remove the profile.

> **NOTE:** In ASTF mode, TRex acquires and releases all ports together. Thus the ports table
> has no checkboxes on an ASTF server. Use *Acquire all*, *Force acquire all…* and
> *Release all* (D-033).

ASTF has no pause function. TRex runs the client side of each flow on the even ports and the
server side on the odd ports. Telemetry shows two more cards (D-025):

- *Flows (ASTF)*: the client and server connections, the active flows, the bytes, the errors
  and the drops.
- *Latency (ASTF)*.

## Start and stop TRex (daemon)

The TRex daemon `trex_daemon_server` is part of each TRex release. It uses port 8090. When the
daemon runs on the host of a server, the GUI can start and stop TRex on that host.

To use the daemon, select *TRex daemon runs on this host* in the server entry. In the entry,
you can also set the default mode, the config file, the cores, the software mode and more
TRex arguments.

The Server page then shows the TRex state: *Stopped*, *Running · STL*, *Running · ASTF* or
*Daemon unreachable*. It also shows these buttons:

- **Start ASTF** and **Start STL** start TRex in that mode. Then the GUI connects. ASTF is
  the default (D-032).
- **Stop TRex** stops TRex for all users. The GUI asks you before it stops TRex.
- **Restart TRex** shows only when the TRex config changed while TRex runs (#51). It stops
  TRex and starts it again in the same mode with the saved config. Then the GUI connects. The
  GUI asks you before it restarts TRex.
- **TRex log** shows the output of TRex.

Thus you can keep and manage a server in the GUI when TRex does not run. To install the
daemon, refer to [Install TRex](Install-TRex#step-3-install-the-trex-daemon-as-a-service)
(D-027).

## TRex config (trex_cfg.yaml)

TRex reads its ports, addresses and CPU cores from a platform config file on the TRex host.
The default file is `/etc/trex_cfg.yaml`. Without this file, TRex does not start. The GUI can
make this file for you. You do not have to log in to the TRex host (D-038).

The **TRex** column of the server list shows where the config comes from:

- *Config: GUI*: the GUI keeps the config. It sends the config to the host at each start.
- *Config: host file*: TRex uses the file on the host.
- *No TRex config*: the host has no file. The GUI shows **Set up TRex config**.

If you click *Start ASTF* or *Start STL* and the host has no config, the guided setup opens.

To make a config, do these steps:

1. On the Server page, click **Set up TRex config** (or **TRex config**).
2. Select the source of the config:
   - **Guided setup**: the GUI reads the network cards of the host and makes a first
     config.
   - **Load from the host**: the GUI uses the file on the host as the start point.
   - **Import file…**: the GUI reads a `trex_cfg.yaml` file from your computer.
3. **Interfaces**: set the TRex ports. Each row is one port. The first row is port 0.
   - *NIC (DPDK)*: TRex uses the card directly, at full rate.
   - *Linux interface (af_packet)*: TRex uses the card or a virtual interface (veth)
     through the Linux kernel, at a lower rate. Use this type for cards that DPDK does not
     support.
   - *Dummy*: a port without a card. Use it to make the number of ports even.
4. **Addresses**: set the IP address and the gateway of each port, or the MAC addresses. To
   connect port 0 to port 1, click **Fill loopback addresses**.
5. **CPU**: set the cores for each port pair. Start with 1.
6. **More**: set the prefix, the memory limit and the port bandwidth, if necessary.
7. **Review**: check the YAML and the warnings. Click **Save**. If TRex is stopped, you can
   click **Save and start**. If TRex runs, you can click **Save and restart** (#51).

Each step explains its settings. The GUI checks the config before it saves it. For example,
TRex needs an even number of ports, and each port needs complete addresses.

> **WARNING:** Do not select a card that the table marks *In use by Linux*. This card is
> usually the management connection. TRex takes the card away from Linux, and you lose the
> connection to the host.

You can change the config at any time. Click **TRex config**. The editor opens at the
review. Select a step to change it. The next start of TRex uses the change.

### Apply a change while TRex runs

TRex reads its config only when it starts. **Save** does not restart TRex, because a restart
stops all traffic and ends every session on TRex, also the sessions of other users (#51).

- **Save and restart STL/ASTF** saves the config. Then the GUI asks: *Restart TRex on
  "<server>"?* Click **Restart TRex** to apply the config now, or **Later**.
- After **Later** (or after **Save**), the **TRex** column shows *▲ Config changed: restart
  TRex to apply* and the button **Restart TRex**. The notice stays until TRex starts with the
  saved config.

The GUI compares the saved config with the config of the running TRex. It reads the file that
TRex uses back from the daemon. Thus the notice is also correct after a restart of the GUI.
The notice also shows when TRex runs with the file of the host and the GUI has a config, or
when you removed the GUI config.

> **NOTE:** The notice is about the TRex config only. A change of the server entry (cores,
> software mode, more TRex arguments) also needs a restart of TRex. The notice does not show
> these changes.

To save, import and export the config, use these functions:

- **Save** keeps the config in the server entry in the GUI.
- **Import file…** (step *Source*) reads a `trex_cfg.yaml` file.
- **Export file** (step *Review*) downloads the config as `trex_cfg.yaml`.
- **Edit YAML** (step *Review*) changes the file directly, for example to add settings that
  the steps do not show. The GUI keeps all settings that it does not know.
- **Remove GUI config** (step *Source*) deletes the config in the GUI. TRex then uses the
  file on the host again.
- The export of the server list also contains the configs.

> **NOTE:** The GUI sends the config with the daemon to the files directory of the daemon
> (`/tmp/trex_files/trex_gui_cfg.yaml`). Then it starts TRex with `--cfg` and this file. The
> GUI sends the file again at each start. Thus a reboot of the host has no effect.

> **NOTE:** The config opens the RPC port and the async port of the server entry. The GUI
> sets these ports in the config automatically.

The API has the same functions:

| Method and path | Function |
|---|---|
| `GET /api/servers/{id}/trex-config/devices` | The network cards of the host |
| `GET /api/servers/{id}/trex-config/host` | The config file on the host |
| `PUT /api/servers/{id}/trex-config` | Save the config (`{"config": {...}}`), or remove it (`{"config": null}`) |
| `POST /api/servers/{id}/daemon/restart` | Stop TRex and start it again (`{"mode": null, "connect": true}`; mode `null` = the mode that runs now) (#51) |
| `GET /api/servers/{id}/trex-config/export` | The saved config as `trex_cfg.yaml` |
| `POST /api/trex-config/check` | Check a config and make its YAML |
| `POST /api/trex-config/parse` | Read a `trex_cfg.yaml` file (the file is the body) |

## Test reports (PDF)

To record a test, do these steps:

1. On the Traffic Profile page or on the Telemetry page, click **Record test…**.
2. Type a name and a note, for example "disconnect the cable of port 1 after 30 s".
3. Do the test. For example, disconnect a cable while the traffic runs.
4. Click **Stop and create report**.

The option *Start loaded traffic now, stop it at the end* is on by default. With this option,
the recording starts the loaded profile on your ports if the profile does not run yet. STL
uses the last rate. ASTF uses the last start options. When you stop the recording, the GUI
stops the traffic (D-031).

During the recording, the GUI server reads the counters of the server one time each second.
It also does this when no browser is open. At the end, it makes a PDF. The **Reports** page
keeps the PDF for all users. On this page, you can download and delete the reports (API:
`/api/reports`).

The cover shows the result (a clean run or the items to examine), the key values and the
table of contents. Each section starts on a new page (D-029). The report contains:

- The setup: the server, the TRex version and mode, the ports with their names, groups and
  roles, and the LLDP/CDP neighbors.
- The traffic actions and their parameters (the profile and its tunables, the start, the rate
  and the stop).
- For each direction, the packets that TRex sent, received and lost.
- For each direction, the **outages**: the time, the lost packets and the **convergence
  time**. The GUI calculates the convergence time from the loss (RFC 6412: lost packets ÷
  send rate). Thus the resolution is one millisecond, although the GUI reads the counters
  only one time each second.
- For each pg_id stream: the exact loss, the minimum, average and maximum latency, the jitter
  and the sequence errors.
- Rate and latency charts that show the outages, the port counters and errors, and the link
  changes.
- The events between the start and the end of the recording (D-035).
- The time reference, if you set one (D-036).

The GUI counts the losses from the port groups (source → destination). Streams with flow or
latency statistics (pg_id) give the most accurate results (D-028).

## Start the traffic

On the **Traffic Profile** page, each port group has a traffic card (on an ASTF server, one
*ASTF* card). Load a profile, then click **Start**.

At each start, the GUI first sets the counters to zero (#43). Thus the counters and the errors
on the Telemetry page are the results of this run only. The **Logs** page shows *Counters
cleared before the start*.

- **STL:** The GUI clears the counters of the ports of the group. Other groups keep their
  counters. TRex keeps the pg_id statistics for the full server. Thus the GUI clears them
  only if no other port sends traffic.
- **ASTF:** The GUI clears all counters, also the client and server flow counters.

The traffic card keeps its values until you unload the profile (#48): the profile file, the
tunables, the multiplier, the duration and the options. A page change (for example to
**Telemetry**) or a reload of the browser does not change them. Below the profile buttons,
the card shows the profile and the tunables that you loaded last (*Loaded: …*).

- To unload the profile, click **Remove all streams** (STL) or **Clear profile** (ASTF). The
  card then shows its default values again.
- If the ports have no streams any more (for example after a TRex restart), the card shows
  *not on TRex now*. Click **Load profile** again. The card keeps the values for this.
- The browser keeps the values per server and per port group. A different browser does not
  show them.

> **NOTE:** While a test recording runs, the GUI does not clear the counters at the start. The
> report uses the counters from the start of the recording. The **Logs** page shows *Counters
> not cleared at start: a recording is running*.

After the start, the GUI opens the **Telemetry** page of this traffic (#44):

- **STL:** The page shows only the ports of the group. The bar at the top shows the group.
  To see all ports again, click **Show all ports**.
- **ASTF:** The page shows the server, with the *Flows (ASTF)* card.

To stay on the Traffic Profile page after the start, set **Open Telemetry after start** to
off. This option is on each traffic card. The browser keeps the option for all cards and all
servers.

## Stop the traffic

The red **Stop traffic** button is in the header of each page. The button is active when a
port of the TRex server sends traffic. It is not important which program started the traffic:
this GUI, the TRex console, a different GUI or a script.

TRex lets only the owner of a port stop the port. If a different program started the
traffic, the GUI asks you first. Then the GUI takes the ports, stops them and releases them
again (D-018).

## Profile library

The Traffic panel shows the example profiles of TRex. These profiles are in the `stl/`
directory of the TRex release in `TREX_CLIENT_PATH` (113 profiles in v3.08). The panel also
shows the profiles in your directories from `--profile-dir`.

You can search the profiles. For each profile, you can see the description and the tunables,
and you can insert their default values. The GUI does not run a profile to show it in the
list. You can also type a different path.

On a usual setup with 2 ports, 108 of the 113 v3.08 examples load. The other examples use
TPG, WLC or NIC functions that this setup does not have (D-017).

## Time reference (NTP/PTP)

All times in the logs and the reports come from the clock of the GUI server. To compare them
with the logs of switches and DUTs, set a time reference. On the **Server** page, use
*Time reference* (D-036).

- **NTP server:** The GUI sends a query to the NTP server every minute, and at the start and
  the end of each recording. It measures the difference between its clock and the NTP clock
  (the offset). Then it shows the reference times. The Logs page shows *Time (NTP)*. The
  reports show the offset, and they show the event times with milliseconds.

  > **NOTE:** The firewalls must allow UDP port 123 from the GUI server to the NTP server.

- **PTP:** Use linuxptp to keep the clock of the GUI host on PTP time. The GUI shows the
  state of ptp4l: the grandmaster, the port state and the offset to the master. Example:

  ```bash
  sudo apt install linuxptp
  sudo ptp4l -i eth0 -2 -s &           # follow the grandmaster (hardware timestamps)
  sudo phc2sys -s eth0 -c CLOCK_REALTIME -w &   # the system clock follows the NIC clock
  ```

  The GUI reads the read-only management socket of ptp4l, `/var/run/ptp4lro` (linuxptp 3.1
  and higher). For this socket, root permissions are not necessary. If the PTP domain is
  not 0, set the domain.

**NTP servers from DHCP (#49):** Below the settings, the card shows the NTP servers that DHCP
gave to the GUI host and to the TRex hosts (DHCP option 42). Click **Use <address>** to
select a server, then click **Save and check**. The GUI reads this data from the helper
`trex-host-netinfo` ([Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper)).
If no DHCP server sends option 42, the card shows *none*.

## Host network (DHCP)

On the **Server** page, the card *Host network (DHCP)* shows each connected server with a
TRex daemon (#50). The host must have the helper `trex-host-netinfo`
([Install TRex, step 7](Install-TRex#step-7-optional-install-the-host-network-helper)).

- **Interfaces:** the IPv4 addresses, the DHCP server and the lease time, the gateway and the
  NTP servers from DHCP.
- **TRex ports:** for each port, the GUI finds the interface with the same MAC address and
  tells if TRex can send with its address:

  | Result | Why |
  |---|---|
  | ✔ usable | *Linux interface (af_packet)* port. Linux keeps the DHCP lease, TRex shares the interface. |
  | ✖ not usable | *NIC (DPDK)* port: Linux loses the interface when TRex starts. Or the interface has no IPv4 address. |

  Warnings: *ARP flux* (two interfaces in one subnet, refer to Install TRex, step 7), no
  gateway from DHCP, a static address, old data (the helper does not run).

- **Use for port N:** sets the port to L3 mode: the host's address is the port's own address,
  and the next hop is the DHCP gateway (you can change it). TRex finds the MAC address of the
  next hop with ARP. The port must be acquired and must not send traffic. The Logs page shows
  *Port N: IPv4 address …, next hop …*.

> **NOTE:** The streams of a profile keep their own IP addresses. To send from the DHCP
> address, the profile must use it (for example as a tunable).
