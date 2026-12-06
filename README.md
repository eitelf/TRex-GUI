# TRex-GUI

An API-first web GUI for [Cisco TRex](https://github.com/cisco-system-traffic-generator/trex-core)
in Stateless (STL) and Advanced Stateful (ASTF) mode.

> **Status:** MVP in progress. Done: adapter layer, bridge API, Docker test server, and the UI
> for connecting, ports, STL traffic control, live telemetry (incl. pg_id latency) and the event
> log, port groups, LLDP/CDP neighbors. See the
> [issues](https://github.com/eitelf/TRex-GUI/issues).

## Architecture

```
Browser UI (React/TS) ──REST/WebSocket──► Bridge (Python/FastAPI)
                                             └─ TrexAdapter ──► official STLClient ──ZMQ──► TRex server
                                                └─ FakeTrexAdapter (tests/demo)
```

- **API-only:** TRex is controlled only through the official client's `@client_api` methods.
  There's no CLI scraping, and tests enforce this ([DECISIONS.md](DECISIONS.md) D-001).
- **A web application:** use it from any current browser on any OS. The GUI server (the
  bridge) runs on **Linux**, next to or near TRex, which is Linux-only itself (D-024).
- Decisions are logged in [DECISIONS.md](DECISIONS.md) and preferences in
  [PREFERENCES.md](PREFERENCES.md).

## Prerequisites

A Linux host (Ubuntu 22.04/24.04 or similar) with:

- Python ≥ 3.10 (distro package);
- Node.js LTS, only to build or develop the UI (distro package or nvm);
- Docker Engine, for the TRex test server and TRex-Demo.

## Backend

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --prefer-binary -e ".[dev,trex]"
python -m pytest              # unit tests; no server needed
```

### The TRex client

The GUI uses the Python client that ships with every TRex release. It isn't vendored in this
repo (D-005). Set `TREX_CLIENT_PATH` to one of these:

- a TRex release directory (e.g. `v3.08/`);
- the client fetched by `python scripts/fetch_trex_client.py`. It downloads TRex v3.08, extracts the client plus the example profiles (about 26 MB) into
  `trex-release/v3.08`, and prints the path to set;
- or the client exported from the test image with
  `python scripts/trex_test_server.py export-client` (`.trex-client/`).

TRex's own patched scapy is used (D-017); only its vendored `pyzmq` is replaced by the pip
package from the `[trex]` extra.

## Test server (Docker) and integration tests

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

A 4-port server (pairs 0↔1 and 2↔3) for the port-group tests (#21) runs next to it:
`python scripts/trex_test_server.py start --name trex-gui-server4 --rpc-port 24501
--async-port 24500 --ports 4`, then set `TREX_SERVER4=127.0.0.1:24501:24500` (integration)
and `E2E_TREX4=127.0.0.1:24501:24500` (e2e).

See [docker/trex-server/README.md](docker/trex-server/README.md). On ARM64 hosts the image
runs under x86_64 emulation, and `start` sets that up.

## Frontend

```sh
cd frontend
npm ci
npm run dev        # http://127.0.0.1:5173, proxies /api to the bridge
npm test && npm run lint && npm run typecheck && npm run build
```

Browser end-to-end tests (real browser, bridge and TRex; start the Docker test server first):

```sh
npx playwright install chromium   # once
export E2E_TREX_HOST=127.0.0.1 E2E_PYTHON=../backend/.venv/bin/python TREX_CLIENT_PATH=../.trex-client
npm run build && npm run e2e
```

## Running the GUI

```sh
cd frontend && npm ci && npm run build && cd ..   # build the UI once
trex-gui --demo                                   # simulated TRex, no server needed
trex-gui --client-path <TRex release dir>         # real TRex; connect from the UI
```

By default the GUI listens on **all interfaces, port 80** (`http://<host>/`, API docs at
`/api/docs`). There's **no login**; it's meant for a trusted lab network (D-015). Common
options (each also settable as an environment variable, see `trex-gui --help`):

| Option | Env variable | Default | Meaning |
|---|---|---|---|
| `--host` | `TREX_GUI_HOST` | `0.0.0.0` | bind address (`127.0.0.1` = this machine only, `::` = IPv6) |
| `--port` | `TREX_GUI_PORT` | `80` | HTTP port; with HTTPS it only redirects (`0` disables it) |
| `--https` | `TREX_GUI_HTTPS=1` | off | serve the GUI over HTTPS |
| `--https-port` | `TREX_GUI_HTTPS_PORT` | `443` | HTTPS port |
| `--tls-cert`, `--tls-key` | `TREX_GUI_TLS_CERT`, `TREX_GUI_TLS_KEY` | self-signed | custom PEM certificate (chain) and key; implies `--https` |
| `--tls-san` | `TREX_GUI_TLS_SAN` | host names | extra names/IPs for the self-signed certificate |
| `--data-dir` | `TREX_GUI_DATA_DIR` | `~/.local/share/trex-gui` (service: `/var/lib/trex-gui`) | server database (`servers.json`) and the self-signed certificate |
| `--seed-server` | `TREX_GUI_SEED_SERVERS` | — | `NAME=HOST[:RPC[:ASYNC]]` added when no server of that name exists |
| `--client-path` | `TREX_CLIENT_PATH` | — | TRex release directory (Python client) |
| `--profile-dir` | `TREX_GUI_PROFILE_DIRS` | — | extra profile folders for the profile library (repeatable; env: `:`/`;`-separated) |
| `--demo` | `TREX_GUI_DEMO=1` | off | simulated TRex |

**HTTPS:** `trex-gui --https` serves `https://<host>/` and redirects `http://<host>/` to it.
Without `--tls-cert/--tls-key`, a **self-signed certificate** is generated on first start and
reused. It covers localhost, 127.0.0.1, ::1 and the host name; add more names with
`--tls-san`. Browsers show a warning for it once. For a trusted certificate, pass your own:

```sh
trex-gui --tls-cert /path/fullchain.pem --tls-key /path/privkey.pem
```

**Servers and the central dashboard:** the **Server** page keeps a database of TRex servers.
Each has a name you choose, an address, ports, a user and when it was last connected. You can
add, edit and delete entries (deleting asks first), and connect several servers at the same
time. The list is stored by the GUI server (`servers.json` in the data directory), so everyone
using this GUI sees the same servers. Every page shows **one server** by default; pick which
one in the header. Tick **Multiple servers** to show several side by side (D-019).

**Moving the server list:** *Export YAML* / *Export JSON* on the Server page download the
list (addresses, ports, user, daemon settings, port groups and port names; no ids). *Import…*
reads such a file (YAML or JSON) into this or another GUI. Entries are merged by name:
known names are updated, new ones added, none deleted. If any entry is invalid, nothing
changes and the error names the entry (D-030). API: `GET /api/servers/export?format=yaml`,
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

**Pages:** the UI has four pages: **Server** (server database, connect, server info), **Traffic Profile** (ports,
port groups, profile library, start/stop per group), **Telemetry** (in separate cards: server totals, rates over time with one colored line per port, per-port counters in small TX/RX tables, per-stream pg_id statistics) and
**Logs** (events and errors). Bookmark them as `http://<host>/#/traffic` etc.

**Port groups:** TRex always tests on pairs of ports: a **source** port that sends and a
**destination** port that receives. Traffic therefore runs on **port groups**, never on a
single port. Each server starts with TRex's pairs (0↔1, 2↔3, …). On the Traffic Profile page
you can **Edit groups**:

- A group holds one or more pairs (source → destination, paired in the order you list them).
  The editor never lets a group lose its last pair, so source and destination counts always
  match.
- Choose **both directions** (the default) or **source → destination only**.
- A port belongs to one group at most.

Each group gets its own traffic card and runs one profile, so a server with 4 or more ports
can run different profiles on different groups at once. The profile is loaded "forward" on
the sources and "reverse" on the destinations. The ports table shows each port's group and
role. Groups are stored per server, with its entry on the GUI server (D-021, D-022).

**Port names and neighbors (LLDP/CDP):** in the ports table you can **Rename** a port (for
example "to DUT eth1"). The name is shown wherever ports are listed and is stored per
server. Tick a port's **Neighbor (LLDP/CDP)** switch to see what is connected to it: the
port listens for LLDP and CDP and advertises itself (port number and name, the server's
name) every 30 s. A *Neighbors* table lists the details (system, port, management address,
capabilities, platform). Discovery needs the port to be owned by this GUI. It runs TRex's
filtered service mode, so test traffic keeps running, but the discovery frames show up in
the port counters (D-023). This works on STL and ASTF servers. On ASTF, TRex switches
this mode for all ports at once, so it stays on until the last port's switch is off
(D-026).

**ASTF (Advanced Stateful):** a TRex server runs either STL or ASTF. The GUI tells them apart
on connect, with nothing to set per server, and shows the mode in the header. On an ASTF
server the Traffic Profile page shows one *ASTF* card for the whole server. You:

- load one profile (the library then lists only ASTF profiles, e.g. TRex's `astf/`
  examples);
- start it with a multiplier (a factor on the profile's connections per second), a
  duration, a latency rate and the *no close* / IPv6 options;
- change the rate while it runs, then stop and clear the profile.

ASTF works on the whole server: TRex acquires and releases all ports together, so on an ASTF
server the port table has no checkboxes. Use *Acquire all*, *Force acquire all…* and
*Release all* (D-033).

There is no pause in ASTF. TRex runs the client side of every flow on the even ports and
the server side on the odd ports. Telemetry adds *Flows (ASTF)* (client vs server
connections, active flows, bytes, errors and drops) and *Latency (ASTF)* (D-025).

**Starting and stopping TRex (daemon):** a server entry can say that TRex's own daemon,
`trex_daemon_server` (part of every TRex release, port 8090), runs on its host. Tick
*TRex daemon runs on this host* in the entry. You can set the default mode, config file,
cores, software mode and more TRex arguments there. The Server page then shows TRex's
state (*Stopped*, *Running · STL*, *Running · ASTF*, *Daemon unreachable*) and offers:

- **Start ASTF** / **Start STL**: start TRex in that mode, then connect (ASTF is the default, D-032);
- **Stop TRex**: shuts TRex down for everyone, after asking;
- **TRex log**: TRex's own output.

So a server can be saved and managed while TRex is down. Set the daemon up on the TRex host
as described in *TRex daemon on the TRex host* below (D-027).

**Test reports (PDF):** to document a test, click **Record test…** on the Traffic Profile or
Telemetry page, then give it a name and a note (e.g. "unplug port 1 after ~30 s"). Run the
test, for example pull a cable while traffic runs, and click **Stop and create report**.
With *Start loaded traffic now, stop it at the end* (on by default), the recording starts
the loaded profile on your ports if it is not running yet (STL with the last rate used,
ASTF with the last start options) and stops the traffic when you end it (D-031).
The GUI server samples the server every second while recording, also with no browser open.
It then renders a PDF that is kept on the **Reports** page for everyone (download, delete;
API: `/api/reports`). The cover shows the verdict (clean run or what to check), the key
figures and the contents; every section starts on a new page (D-029). The report contains:

- the setup: server, TRex version and mode, ports with names, groups and roles, LLDP/CDP
  neighbors;
- the traffic actions with their parameters (profile and tunables, start/rate/stop);
- per direction, packets sent, received and lost, and the **outages**: when they happened,
  the lost packets and the **convergence time**. That time is loss-derived (RFC 6412:
  lost packets ÷ send rate), so it has millisecond resolution although samples are taken
  once a second;
- per pg_id stream, the exact loss plus min/avg/max latency, jitter and sequence errors;
- rate and latency charts with the outages marked, port counters and errors, link
  changes, and the events.

Losses are counted from the port groups (source -> destination). Streams with flow or
latency statistics (pg_id) give the most precise results (D-028).

**Stopping traffic:** the red **Stop traffic** button in the header is active on every page
whenever any port on the TRex server is sending, whoever started it (this GUI, the TRex
console, another GUI or a script). TRex only lets a port's owner stop it, so for traffic
started elsewhere the GUI asks first, then takes those ports over, stops them and releases
them again (D-018).

**Profile library:** the Traffic panel lists TRex's bundled example profiles (`stl/` of the
TRex release in `TREX_CLIENT_PATH`: 113 in v3.08), plus your own folders from
`--profile-dir`. You can search, see each profile's description and tunables, and insert
their defaults. Profiles are listed without running them; any other path can still be typed
in. 108 of the 113 v3.08 examples load on a plain 2-port setup; the rest need TPG, WLC or
NIC features (D-017).

Ports 80/443 need root rights on Linux: use the systemd service
below, or pick unprivileged ports for a quick try: `trex-gui --port 8080`.

## Local demo container (TRex-Demo)

A permanent all-in-one container for testing and demos on your own machine. It runs TRex
v3.08 with **4 ports** (0↔1 and 2↔3 looped to each other, so you can try port groups and
run different profiles at the same time), TRex's **daemon** (`trex_daemon_server`) **and**
the GUI, already set up to use that TRex. You start and stop TRex from the GUI and choose
**STL or ASTF** each time (D-027). After ASTF traffic, the emulated port link can replay
old frames (counters move while idle, old LLDP/CDP neighbors come back); stopping and
starting TRex from the GUI clears it (D-026).
It restarts on its own after a crash, a Docker restart or a reboot (D-016).

```sh
python scripts/trex_demo.py up       # first run builds the images (~10 min), then starts
python scripts/trex_demo.py status   # health and URLs
python scripts/trex_demo.py logs
python scripts/trex_demo.py down     # stop and remove (settings and certificate are kept)
```

Open **http://127.0.0.1/**. The Server page already lists **TRex-Demo (this container)**.
TRex is stopped at first: click **Start ASTF** (the default) or **Start STL** (about 10 s under
emulation; the GUI connects by itself). Example profiles are under `/opt/trex/stl/` (e.g. `/opt/trex/stl/udp_1pkt_simple.py`).
Your own profiles go into `docker/demo/profiles/` and appear as `/profiles/<file>`.

- **Settings:** copy `docker/demo/.env.example` to `docker/demo/.env`, then run `up` again.
  The settings are the bind address (default `127.0.0.1` = this machine only; `0.0.0.0` to
  show it on your network, with no login), the ports, HTTPS with a self-signed certificate,
  the profile folder and the number of TRex ports (`TREX_DEMO_PORTS=4` or `2`).
- **Starts with the computer:** in Docker Desktop, enable *Settings → General → Start Docker
  Desktop when you sign in*. On ARM64 machines the `TRex-Demo-binfmt` helper container
  restores x86_64 emulation after every Docker start.
- **Local tools and tests** can use the demo's TRex at `127.0.0.1:4501`. With 4 ports it
  serves the port-group tests (`TREX_SERVER4=127.0.0.1:4501:4500`); the 2-port tests need
  `TREX_DEMO_PORTS=2` or the test server (`scripts/trex_test_server.py`). The demo uses the
  same host ports as the test server, so run only one of them on 4501 at a time.
- **After pulling new code:** `python scripts/trex_demo.py rebuild`.

## Install and run on Linux

Tested on Ubuntu 24.04. Other systemd distributions (Debian 12, RHEL/Rocky 9, …) work the
same way, with their own package manager. The GUI runs as a **systemd service** under an
unprivileged `trex-gui` user. It gets only the capability to bind ports 80/443, and it starts
at boot.

**1. Prerequisites:** Python ≥ 3.10 with venv, git, curl, and Node.js ≥ 20. Node is only
needed to build the UI; you can also build `frontend/dist` on another machine and copy it.

```sh
sudo apt update
sudo apt install -y python3 python3-venv git curl ca-certificates
# Node.js 22 LTS (the distribution's nodejs package is too old on Ubuntu 22.04/24.04)
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
```

**2. TRex Python client.** If TRex runs on this host, use its release directory (e.g.
`/opt/trex/v3.08`). Otherwise download the release and extract only the client and the
example profiles (`stl/`, shown in the GUI's profile library):

```sh
sudo mkdir -p /opt/trex && cd /opt/trex
sudo curl -fLO https://trex-tgn.cisco.com/trex/release/v3.08.tar.gz
sudo tar -xzf v3.08.tar.gz v3.08/automation/trex_control_plane/interactive v3.08/external_libs v3.08/stl
sudo rm v3.08.tar.gz
```

**3. Service user and code:**

```sh
sudo useradd --system --home-dir /opt/trex-gui --shell /usr/sbin/nologin trex-gui
sudo mkdir -p /opt/trex-gui
sudo git clone https://github.com/eitelf/TRex-GUI.git /opt/trex-gui/src
```

(The repository is private: git asks for credentials. A GitHub personal access token with
read access works as the password.)

**4. Build the UI and install the GUI into a virtual environment:**

```sh
cd /opt/trex-gui/src/frontend
sudo npm ci && sudo npm run build
sudo python3 -m venv /opt/trex-gui/venv
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
```

**5. Configure:** the defaults are port 80 on all interfaces, the TRex client in
`/opt/trex/v3.08`, and HTTP only. Edit the file to change them, e.g. to enable HTTPS.

```sh
sudo install -d -m 755 /etc/trex-gui
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.env /etc/trex-gui/trex-gui.env
sudoedit /etc/trex-gui/trex-gui.env
```

**6. Install and start the service:**

```sh
sudo install -m 644 /opt/trex-gui/src/deploy/linux/trex-gui.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now trex-gui
systemctl status trex-gui          # should be "active (running)"
journalctl -u trex-gui -f          # logs (shows the URL and certificate details)
```

Open `http://<server>/` in a browser. If a firewall is active, allow the ports:
`sudo ufw allow 80,443/tcp`, or on RHEL `sudo firewall-cmd --permanent --add-service={http,https} && sudo firewall-cmd --reload`.

**HTTPS on 443:** set `TREX_GUI_HTTPS=1` in `/etc/trex-gui/trex-gui.env`, then
`sudo systemctl restart trex-gui`. The self-signed certificate is created in
`/var/lib/trex-gui/`. For your own certificate, also set `TREX_GUI_TLS_CERT` and
`TREX_GUI_TLS_KEY`, and make the key readable by the service:
`sudo chown root:trex-gui privkey.pem && sudo chmod 640 privkey.pem`.

**Update:**

```sh
cd /opt/trex-gui/src && sudo git pull
cd frontend && sudo npm ci && sudo npm run build
sudo /opt/trex-gui/venv/bin/pip install --prefer-binary "/opt/trex-gui/src/backend[trex]"
sudo systemctl restart trex-gui
```

**Run without systemd** (a quick test as your own user): create a venv and install as in
step 4, then run `.venv/bin/trex-gui --port 8080 --client-path /opt/trex/v3.08`. Port 80
needs the service, root, or `sudo setcap cap_net_bind_service=+ep "$(readlink -f .venv/bin/python)"`.

**Uninstall:**

```sh
sudo systemctl disable --now trex-gui
sudo rm /etc/systemd/system/trex-gui.service && sudo systemctl daemon-reload
sudo rm -rf /opt/trex-gui /etc/trex-gui /var/lib/trex-gui && sudo userdel trex-gui
```

## TRex daemon on the TRex host

To start and stop TRex from the GUI, run TRex's daemon on each TRex host. It's part of the
TRex release: `trex_daemon_server`, JSON-RPC on port 8090, runs as root because TRex needs
it. Example for a release in `/opt/trex/v3.08`:

```sh
sudo tee /etc/systemd/system/trex-daemon.service >/dev/null <<'EOF'
[Unit]
Description=TRex daemon (starts/stops TRex for the TRex GUI)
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

Open port 8090 only to the GUI server. The daemon has no authentication, like TRex's own
RPC ports. In the GUI, edit the server entry and tick *TRex daemon runs on this host*. The
GUI only sends start options that consist of letters, digits and `_ = . , : / @ + -`.

## Time reference (NTP/PTP)

Every time in the logs and reports comes from the GUI server's clock. To match them with the
logs of switches and DUTs, set a reference on the **Server** page under *Time reference*
(D-036):

- **NTP server:** the GUI queries it every minute (and at the start and end of each
  recording), measures how far its own clock is off, and shows reference times. The
  Logs page says *Time (NTP)*, and reports state the offset and list events with a
  millisecond clock. Firewalls must let UDP 123 through from the GUI server.
- **PTP:** let linuxptp keep the GUI host's clock in PTP time, and the GUI reports ptp4l's
  state (grandmaster, port state, offset to the master). For example:

  ```bash
  sudo apt install linuxptp
  sudo ptp4l -i eth0 -2 -s &           # follow the grandmaster (hardware timestamping)
  sudo phc2sys -s eth0 -c CLOCK_REALTIME -w &   # system clock follows the NIC clock
  ```

  The GUI reads ptp4l's read-only management socket `/var/run/ptp4lro` (linuxptp 3.1+),
  which needs no root. Set the PTP domain if it is not 0.

## Contributing

Work is driven by GitHub Issues. Use Conventional Commits with `Refs #n` / `Fixes #n`, and CI
must be green on all three OSes.

## License

MIT. TRex itself is a separate project under its own license.
