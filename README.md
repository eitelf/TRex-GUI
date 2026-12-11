# TRex-GUI

TRex-GUI is a web GUI for [Cisco TRex](https://github.com/cisco-system-traffic-generator/trex-core).
It controls TRex in Stateless (STL) mode and in Advanced Stateful (ASTF) mode.

> **Status:** The project is in development. For the current work, refer to the
> [issues](https://github.com/eitelf/TRex-GUI/issues).

The GUI has these functions:

- It keeps a list of TRex servers and connects to one or more of them.
- It acquires and releases ports, and it controls port groups.
- It starts, changes and stops STL and ASTF traffic.
- It shows live telemetry, which includes pg_id latency.
- It shows LLDP/CDP neighbors and an event log.
- It starts and stops TRex with the TRex daemon.
- It records tests and makes PDF reports.
- It compares its clock with an NTP or PTP time reference.

This document uses ASD-STE100 Simplified Technical English (D-037).

## Architecture

```
Browser UI (React/TS) ──REST/WebSocket──► Bridge (Python/FastAPI)
                                             └─ TrexAdapter ──► official STLClient ──ZMQ──► TRex server
                                                └─ FakeTrexAdapter (tests/demo)
```

- **API only:** The GUI controls TRex only with the `@client_api` methods of the official
  TRex client. The GUI does not read CLI output. Tests make sure of this (D-001).
- **Web application:** You can use the GUI in a current browser on all operating systems.
  The GUI server (the bridge) runs on **Linux**, near TRex. TRex also runs only on Linux
  (D-024).
- [DECISIONS.md](DECISIONS.md) records the decisions. [PREFERENCES.md](PREFERENCES.md)
  records the preferences.

## Prerequisites

You must have a Linux host (Ubuntu 22.04, Ubuntu 24.04 or a similar distribution) with these
items:

- Python 3.10 or higher (the distribution package).
- Node.js LTS (the distribution package or nvm). Node.js is necessary only to build or to
  develop the UI.
- Docker Engine, for the TRex test server and TRex-Demo.

## Backend

To install the backend and to run the unit tests, do these commands:

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --prefer-binary -e ".[dev,trex]"
python -m pytest              # unit tests; a TRex server is not necessary
```

### The TRex client

The GUI uses the Python client that is in each TRex release. This repository does not
contain the client (D-005). Set `TREX_CLIENT_PATH` to one of these directories:

- A TRex release directory, for example `v3.08/`.
- The directory from `python scripts/fetch_trex_client.py`. This script downloads TRex
  v3.08. It extracts the client and the example profiles (approximately 26 MB) into
  `trex-release/v3.08`. Then it shows the path to set.
- The directory `.trex-client/`. To make it, export the client from the test image with
  `python scripts/trex_test_server.py export-client`.

The GUI uses the scapy version that TRex supplies with its own changes (D-017). The GUI
replaces only the `pyzmq` package of TRex. The `[trex]` extra installs `pyzmq` from pip.

## Test server (Docker) and integration tests

To start the test server and to run the integration tests, do these commands:

```sh
python scripts/trex_test_server.py build
python scripts/trex_test_server.py start
python scripts/trex_test_server.py export-client
cd backend
export TREX_SERVER=127.0.0.1 TREX_CLIENT_PATH=../.trex-client
# ASTF (#8): python ../scripts/trex_test_server.py start --name trex-gui-astf \
#   --rpc-port 34501 --async-port 34500 --mode astf
export TREX_SERVER_ASTF=127.0.0.1:34501:34500
python -m pytest -m integration tests/integration
python ../scripts/trex_test_server.py stop
```

The port-group tests (#21) use a second test server with 4 ports. Its port pairs are 0↔1
and 2↔3. This server runs together with the first server:

1. Start the server with `python scripts/trex_test_server.py start --name trex-gui-server4
   --rpc-port 24501 --async-port 24500 --ports 4`.
2. For the integration tests, set `TREX_SERVER4=127.0.0.1:24501:24500`.
3. For the e2e tests, set `E2E_TREX4=127.0.0.1:24501:24500`.

For more data, refer to [docker/trex-server/README.md](docker/trex-server/README.md). On
ARM64 hosts, the image runs with x86_64 emulation. The `start` command sets up the emulation.

## Frontend

To install the UI and to do the checks, do these commands:

```sh
cd frontend
npm ci
npm run dev        # http://127.0.0.1:5173; sends /api to the bridge
npm test && npm run lint && npm run typecheck && npm run build
```

The end-to-end tests use a real browser, the bridge and TRex. Start the Docker test server
before you run them:

```sh
npx playwright install chromium   # do this one time
export E2E_TREX_HOST=127.0.0.1 E2E_PYTHON=../backend/.venv/bin/python TREX_CLIENT_PATH=../.trex-client
npm run build && npm run e2e
```

## Run the GUI

```sh
cd frontend && npm ci && npm run build && cd ..   # build the UI one time
trex-gui --demo                                   # simulated TRex; a TRex server is not necessary
trex-gui --client-path <TRex release dir>         # real TRex; connect to it in the UI
```

By default, the GUI listens on **all interfaces, port 80** (`http://<host>/`). The API
documentation is at `/api/docs`.

> **WARNING:** The GUI has no login. Use the GUI only on a trusted lab network (D-015).

> **NOTE:** On Linux, only root can use ports 80 and 443. Use the systemd service (refer to
> [Install and run on Linux](#install-and-run-on-linux)). For a quick test, use a port
> above 1023, for example `trex-gui --port 8080`.

You can set each option on the command line or as an environment variable. For all the
options, refer to `trex-gui --help`.

| Option | Environment variable | Default | Function |
|---|---|---|---|
| `--host` | `TREX_GUI_HOST` | `0.0.0.0` | The address that the GUI listens on. `127.0.0.1` = only this computer. `::` = IPv6. |
| `--port` | `TREX_GUI_PORT` | `80` | The HTTP port. With HTTPS, this port only sends browsers to HTTPS. `0` disables the port. |
| `--https` | `TREX_GUI_HTTPS=1` | off | Use HTTPS. |
| `--https-port` | `TREX_GUI_HTTPS_PORT` | `443` | The HTTPS port. |
| `--tls-cert`, `--tls-key` | `TREX_GUI_TLS_CERT`, `TREX_GUI_TLS_KEY` | self-signed | Your PEM certificate (chain) and key. These options also set `--https`. |
| `--tls-san` | `TREX_GUI_TLS_SAN` | host names | More names and IP addresses for the self-signed certificate. |
| `--data-dir` | `TREX_GUI_DATA_DIR` | `~/.local/share/trex-gui` (service: `/var/lib/trex-gui`) | The directory for the server database (`servers.json`), the reports, the time reference and the self-signed certificate. |
| `--seed-server` | `TREX_GUI_SEED_SERVERS` | — | `NAME=HOST[:RPC[:ASYNC]]`. The GUI adds this server if no server has this name. |
| `--client-path` | `TREX_CLIENT_PATH` | — | The TRex release directory (Python client). |
| `--profile-dir` | `TREX_GUI_PROFILE_DIRS` | — | More profile directories for the profile library. You can use this option more than one time. In the environment variable, put `:` or `;` between the directories. |
| `--demo` | `TREX_GUI_DEMO=1` | off | Use a simulated TRex. |

### HTTPS

With `trex-gui --https`, the GUI uses `https://<host>/`. It sends browsers from
`http://<host>/` to this address.

If you do not set `--tls-cert` and `--tls-key`, the GUI makes a **self-signed certificate**
at the first start. It uses this certificate again at each start. The certificate is for
localhost, 127.0.0.1, ::1 and the host name. To add more names, use `--tls-san`. Browsers
show a warning for this certificate one time.

To use a trusted certificate, give your certificate and your key:

```sh
trex-gui --tls-cert /path/fullchain.pem --tls-key /path/privkey.pem
```

## Use the GUI

### Pages

The UI has five pages:

- **Server:** the server database, the connection and the server data.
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

### Servers and the dashboard

The **Server** page has a database of TRex servers. Each entry has a name, an address, ports,
a user and the time of the last connection. You can add, edit and delete entries. Before the
GUI deletes an entry, it asks you. You can connect to more than one server at the same time.

The GUI server keeps the list in `servers.json` in the data directory. Thus all users of this
GUI see the same servers.

By default, each page shows **one server**. Select this server in the header. To show more
servers side by side, select **Multiple servers** (D-019).

### Export and import the server list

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

### Port groups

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

### Port names and neighbors (LLDP/CDP)

To give a port a name (for example "to DUT eth1"), click **Rename** in the ports table. The
GUI shows this name in all port lists. It keeps the name for each server.

To see the device that is connected to a port, set the **Neighbor (LLDP/CDP)** switch of the
port to on. The port then listens for LLDP and CDP. Every 30 s, the port also sends its port
number, its port name and the server name. The *Neighbors* table shows the data: system,
port, management address, capabilities and platform.

> **NOTE:** This function operates only on ports that this GUI owns. It uses the filtered
> service mode of TRex (D-023). Thus the test traffic continues, but the port counters also
> count the discovery frames.

This function operates on STL and ASTF servers. On ASTF, TRex sets this mode for all ports
together. Thus the mode stays on until you set the switch of the last port to off (D-026).

On a port of the type *Linux interface (af_packet)*, the kernel drops LLDP and CDP frames
before TRex gets them. Thus the GUI sets the port to promiscuous mode while the switch is on,
and sets it back to off when you set the switch to off or release the port (D-039). You do
not have to change the host.

### ASTF (Advanced Stateful)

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

### Start and stop TRex (daemon)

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
- **TRex log** shows the output of TRex.

Thus you can keep and manage a server in the GUI when TRex does not run. To install the
daemon, refer to [TRex daemon on the TRex host](#trex-daemon-on-the-trex-host) (D-027).

### TRex config (trex_cfg.yaml)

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
7. **Review**: check the YAML and the warnings. Click **Save**, or **Save and start**.

Each step explains its settings. The GUI checks the config before it saves it. For example,
TRex needs an even number of ports, and each port needs complete addresses.

> **WARNING:** Do not select a card that the table marks *In use by Linux*. This card is
> usually the management connection. TRex takes the card away from Linux, and you lose the
> connection to the host.

You can change the config at any time. Click **TRex config**. The editor opens at the
review. Select a step to change it. The next start of TRex uses the change.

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
| `GET /api/servers/{id}/trex-config/export` | The saved config as `trex_cfg.yaml` |
| `POST /api/trex-config/check` | Check a config and make its YAML |
| `POST /api/trex-config/parse` | Read a `trex_cfg.yaml` file (the file is the body) |

### Test reports (PDF)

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

### Stop the traffic

The red **Stop traffic** button is in the header of each page. The button is active when a
port of the TRex server sends traffic. It is not important which program started the traffic:
this GUI, the TRex console, a different GUI or a script.

TRex lets only the owner of a port stop the port. If a different program started the
traffic, the GUI asks you first. Then the GUI takes the ports, stops them and releases them
again (D-018).

### Profile library

The Traffic panel shows the example profiles of TRex. These profiles are in the `stl/`
directory of the TRex release in `TREX_CLIENT_PATH` (113 profiles in v3.08). The panel also
shows the profiles in your directories from `--profile-dir`.

You can search the profiles. For each profile, you can see the description and the tunables,
and you can insert their default values. The GUI does not run a profile to show it in the
list. You can also type a different path.

On a usual setup with 2 ports, 108 of the 113 v3.08 examples load. The other examples use
TPG, WLC or NIC functions that this setup does not have (D-017).

## Local demo container (TRex-Demo)

TRex-Demo is a permanent container for tests and demonstrations on your computer. It
contains these items:

- TRex v3.08 with **4 ports**. The pairs 0↔1 and 2↔3 are connected. Thus you can try port
  groups and run different profiles at the same time.
- The TRex daemon (`trex_daemon_server`).
- The GUI, with the settings for this TRex.

You start and stop TRex in the GUI. Each time, you select **STL** or **ASTF** (D-027). The
container starts again automatically after a crash, a Docker restart or a reboot (D-016).

> **NOTE:** After ASTF traffic, the emulated port link can send old frames again. Thus the
> counters can change when no traffic runs, and old LLDP/CDP neighbors can show again. To
> clear this, stop TRex and start it again in the GUI (D-026).

```sh
python scripts/trex_demo.py up       # the first run builds the images (approximately 10 min), then starts them
python scripts/trex_demo.py status   # health and URLs
python scripts/trex_demo.py logs
python scripts/trex_demo.py down     # stop and remove (the settings and the certificate stay)
```

To use the demo, do these steps:

1. Open **http://127.0.0.1/**. The Server page shows the entry **TRex-Demo (this
   container)**. At first, TRex is stopped.
2. Click **Start ASTF** (the default) or **Start STL**. Under emulation, TRex starts in
   approximately 10 s. Then the GUI connects automatically.
3. Load a profile. The example profiles are in `/opt/trex/stl/`, for example
   `/opt/trex/stl/udp_1pkt_simple.py`.

Put your own profiles in `docker/demo/profiles/`. The GUI shows them as `/profiles/<file>`.

- **Settings:** Copy `docker/demo/.env.example` to `docker/demo/.env`. Change the settings,
  then do `up` again. These are the settings:
  - The bind address. With the default `127.0.0.1`, only this computer has access. With
    `0.0.0.0`, the GUI is available on your network, without a login.
  - The ports.
  - HTTPS with a self-signed certificate.
  - The profile directory.
  - The number of TRex ports (`TREX_DEMO_PORTS=4` or `2`).
- **Start with the computer:** In Docker Desktop, set *Settings → General → Start Docker
  Desktop when you sign in* to on. On ARM64 computers, the `TRex-Demo-binfmt` helper container
  sets up the x86_64 emulation again after each Docker start.
- **Local tools and tests:** They can use the TRex of the demo at `127.0.0.1:4501`. With 4
  ports, the demo is applicable to the port-group tests (`TREX_SERVER4=127.0.0.1:4501:4500`).
  For the tests with 2 ports, set `TREX_DEMO_PORTS=2` or use the test server
  (`scripts/trex_test_server.py`).
- **Host ports:** The demo and the test server use the same host ports. Thus run only one of
  them on port 4501 at a time.
- **New code:** After you get new code, do `python scripts/trex_demo.py rebuild`.

## Install and run on Linux

These instructions are tested on Ubuntu 24.04. Other distributions with systemd (Debian 12,
RHEL/Rocky 9 and more) use the same procedure with their own package manager.

The GUI runs as a **systemd service** with the user `trex-gui`. This user has no root
permissions. It has only the permission to use ports 80 and 443. The service starts when the
computer starts.

**Step 1. Install the prerequisites:** Python 3.10 or higher with venv, git, curl and
Node.js 20 or higher. Node.js is necessary only to build the UI. You can also build
`frontend/dist` on a different computer and copy it.

```sh
sudo apt update
sudo apt install -y python3 python3-venv git curl ca-certificates
# Node.js 22 LTS (on Ubuntu 22.04 and 24.04, the nodejs package of the distribution is too old)
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
```

**Step 2. Get the TRex Python client:** If TRex runs on this host, use its release directory
(for example `/opt/trex/v3.08`). If not, download the release. Extract only the client and
the example profiles (`stl/`). The profile library of the GUI shows these profiles.

```sh
sudo mkdir -p /opt/trex && cd /opt/trex
sudo curl -fLO https://trex-tgn.cisco.com/trex/release/v3.08.tar.gz
sudo tar -xzf v3.08.tar.gz v3.08/automation/trex_control_plane/interactive v3.08/external_libs v3.08/stl
sudo rm v3.08.tar.gz
```

**Step 3. Make the service user and get the code:**

```sh
sudo useradd --system --home-dir /opt/trex-gui --shell /usr/sbin/nologin trex-gui
sudo mkdir -p /opt/trex-gui
sudo git clone https://github.com/eitelf/TRex-GUI.git /opt/trex-gui/src
```

> **NOTE:** The repository is private. Thus git asks for credentials. As the password, use a
> GitHub personal access token with read access.

**Step 4. Build the UI and install the GUI in a virtual environment:**

```sh
cd /opt/trex-gui/src/frontend
sudo npm ci && sudo npm run build
sudo python3 -m venv /opt/trex-gui/venv
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
```

**Step 5. Configure the GUI:** The defaults are port 80 on all interfaces, the TRex client in
`/opt/trex/v3.08`, and HTTP only. To change them, edit the file. For example, you can enable
HTTPS in this file.

```sh
sudo install -d -m 755 /etc/trex-gui
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.env /etc/trex-gui/trex-gui.env
sudoedit /etc/trex-gui/trex-gui.env
```

**Step 6. Install and start the service:**

```sh
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now trex-gui
systemctl status trex-gui          # the status must be "active (running)"
journalctl -u trex-gui -f          # logs (they show the URL and the certificate data)
```

Open `http://<server>/` in a browser. If a firewall is active, open the ports:
`sudo ufw allow 80,443/tcp`. On RHEL, use
`sudo firewall-cmd --permanent --add-service={http,https} && sudo firewall-cmd --reload`.

### HTTPS on port 443

1. In `/etc/trex-gui/trex-gui.env`, set `TREX_GUI_HTTPS=1`.
2. Do `sudo systemctl restart trex-gui`.

The GUI makes the self-signed certificate in `/var/lib/trex-gui/`. To use your own
certificate, also set `TREX_GUI_TLS_CERT` and `TREX_GUI_TLS_KEY`. Then give the service
permission to read the key: `sudo chown root:trex-gui privkey.pem && sudo chmod 640 privkey.pem`.

### Update

```sh
cd /opt/trex-gui/src && sudo git pull
cd frontend && sudo npm ci && sudo npm run build
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
sudo systemctl restart trex-gui
```

### Run without systemd

For a quick test with your own user, do these steps:

1. Make a venv and install the GUI as in step 4.
2. Do `.venv/bin/trex-gui --port 8080 --client-path /opt/trex/v3.08`.

To use port 80, use the service or root. Alternatively, give Python the permission:
`sudo setcap cap_net_bind_service=+ep "$(readlink -f .venv/bin/python)"`.

### Uninstall

```sh
sudo systemctl disable --now trex-gui
sudo rm /etc/systemd/system/trex-gui.service && sudo systemctl daemon-reload
sudo rm -rf /opt/trex-gui /etc/trex-gui /var/lib/trex-gui && sudo userdel trex-gui
```

## TRex daemon on the TRex host

To start and stop TRex in the GUI, run the TRex daemon on each TRex host. The daemon
`trex_daemon_server` is part of the TRex release. It uses JSON-RPC on port 8090. It runs as
root because TRex must have root permissions.

This example is for a release in `/opt/trex/v3.08`:

```sh
sudo tee /etc/systemd/system/trex-daemon.service >/dev/null <<'EOF'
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
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now trex-daemon
```

> **WARNING:** The daemon has no authentication, the same as the RPC ports of TRex. Open port
> 8090 only for the GUI server.

In the GUI, edit the server entry and select *TRex daemon runs on this host*. The GUI sends
only start options with letters, digits and these characters: `_ = . , : / @ + -`.

If the host has no `/etc/trex_cfg.yaml`, make the config in the GUI. Refer to
[TRex config (trex_cfg.yaml)](#trex-config-trex_cfgyaml).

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

## Contributing

GitHub Issues control the work. Use Conventional Commits with `Refs #n` or `Fixes #n`. All CI
jobs must pass before you push. Write the documentation in ASD-STE100 Simplified Technical
English (D-037).

## License

MIT. TRex is a separate project with its own license.
