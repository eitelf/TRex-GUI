# Development

This page is for developers of the GUI. To install and use the GUI, refer to
[Install TRex](Install-TRex) and [Install the GUI server](Install-GUI-Server).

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
- [DECISIONS.md](https://github.com/eitelf/TRex-GUI/blob/main/DECISIONS.md) records the decisions. [PREFERENCES.md](https://github.com/eitelf/TRex-GUI/blob/main/PREFERENCES.md)
  records the preferences.

The bridge has three layers (D-002): the **adapter** (`backend/src/trex_gui/adapter`) is the
only code that uses the TRex client. The **service** (`backend/src/trex_gui/service`) has the
REST/WebSocket API. The **UI** (`frontend/`) uses only this API.

**Host data that the daemon cannot give (D-043):** the IP addresses and DHCP leases of a
TRex host come from the helper `deploy/linux/trex-host-netinfo` on that host. The helper is a
Python 3 script (standard library only) that a systemd timer starts every 30 s. It writes
JSON version 1 into the daemon's files folder (`/tmp/trex_files/host_netinfo.json`) and into
`/run/trex-host-netinfo.json`. The bridge reads the first file with the daemon's `get_file`
(`OfficialDaemon.host_network`) and the second file as a local file (NTP of the GUI host).
`backend/src/trex_gui/hostnet.py` reads the JSON and makes the verdict for each TRex port
(`port_verdicts`). The helper runs commands (`ip`, `nmcli`); the code in `src` does not.

| Endpoint | Function |
|---|---|
| `GET /api/servers/{id}/host-network` | The interfaces of the host and the verdict for each TRex port (#50) |
| `POST /api/servers/{id}/ports/ipv4` | L3 mode of a port: `set_l3_mode` in service mode (#50) |
| `GET /api/timeref/dhcp-ntp` | The NTP servers from DHCP of the GUI host and the TRex hosts (#49) |

The simulated adapter (`--demo`, tests) reports the driver `net_af_packet` for its ports, and
`FakeDaemon` gives helper data (a host name that contains `nohostnet` gives no data).

## Prerequisites

You must have a Linux host (Ubuntu 22.04, Ubuntu 24.04 or a similar distribution) with
these items:

- Python 3.10 or higher.
- Node.js LTS (the distribution package or nvm).
- Docker Engine, for the TRex test server and TRex-Demo. Refer to [Testing](Testing).

## Get the code

```sh
git clone https://github.com/eitelf/TRex-GUI.git
cd TRex-GUI
```

## Backend

To install the backend and to run the unit tests, do these commands:

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --prefer-binary -e ".[dev,trex]"
python -m pytest              # unit tests; a TRex server is not necessary
```

## The TRex client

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

## Frontend

To install the UI and to do the checks, do these commands:

```sh
cd frontend
npm ci
npm run dev        # http://127.0.0.1:5173; sends /api to the bridge
npm test && npm run lint && npm run typecheck && npm run build
```

## Run the GUI from the source

```sh
cd frontend && npm ci && npm run build && cd ..   # build the UI one time
trex-gui --demo                                   # simulated TRex; a TRex server is not necessary
trex-gui --client-path <TRex release dir>         # real TRex; connect to it in the UI
```

The UI development server (`npm run dev`, port 5173) sends `/api` to the bridge at
`http://127.0.0.1:8765`. Start the bridge with
`trex-gui --demo --host 127.0.0.1 --port 8765 --no-browser`. To use a different bridge, set
`TREX_GUI_BRIDGE`.
For all the options, refer to [Install the GUI server: Settings](Install-GUI-Server#settings).

## Rules for contributions

- GitHub Issues control the work. Open or select an issue before you start.
- Use Conventional Commits with `Refs #n` or `Fixes #n`.
- All CI jobs must pass before you push. Refer to [Testing](Testing#ci-jobs).
- The GUI controls TRex only with the `@client_api` methods of the official client. It does
  not read CLI output and it does not start processes. Tests make sure of this (D-001). The
  host helper `deploy/linux/trex-host-netinfo` runs on the TRex host, not in the GUI. It is
  the only code that starts processes (D-043).
- Record each decision in
  [DECISIONS.md](https://github.com/eitelf/TRex-GUI/blob/main/DECISIONS.md) (date, reason,
  rejected alternatives).
- Write the documentation in ASD-STE100 Simplified Technical English (D-037).

## Documentation

The source of this wiki is in `docs/wiki` (D-040). The workflow `.github/workflows/wiki.yml`
publishes it to the GitHub wiki after each push to `main` that changes `docs/wiki`. Each file
is one page. The file name is the page name (`Install-TRex.md` → page *Install TRex*).
`_Sidebar.md` is the navigation.

- Put the pages for users in the track *Install and operate*, and the pages for developers
  in the track *Develop and test*. The sidebar and the [Home](Home) page show the two tracks.
- Link to other pages with the page name, for example `[First steps](First-Steps)`.
- The CI job *Linux install* runs the commands of steps 1 to 6 of
  [Install the GUI server](Install-GUI-Server). Thus, keep these commands correct and
  complete. The script `scripts/install_steps.py` extracts them.
