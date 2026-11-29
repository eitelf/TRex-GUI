# TRex-GUI

An API-first web GUI for [Cisco TRex](https://github.com/cisco-system-traffic-generator/trex-core),
starting with Stateless (STL) mode.

> **Status:** MVP in progress. Done: adapter layer, bridge API, Docker test server, and the UI
> for connecting, ports, STL traffic control, live telemetry (incl. pg_id latency) and the event
> log. Remaining for the MVP: cross-platform install docs; see the
> [issues](https://github.com/eitelf/TRex-GUI/issues).

## Architecture

```
Browser UI (React/TS) ──REST/WebSocket──► Bridge (Python/FastAPI)
                                             └─ TrexAdapter ──► official STLClient ──ZMQ──► TRex server
                                                └─ FakeTrexAdapter (tests/demo)
```

- **API-only:** TRex is controlled only through the official client's `@client_api` methods.
  There's no CLI scraping, and tests enforce this ([DECISIONS.md](DECISIONS.md) D-001).
- **Runs on Linux, macOS and Windows.** The TRex *server* itself is Linux/x86_64 only.
- Decisions are logged in [DECISIONS.md](DECISIONS.md) and preferences in
  [PREFERENCES.md](PREFERENCES.md).

## Prerequisites

| | Windows | macOS | Linux |
|---|---|---|---|
| Python ≥ 3.10 | `winget install Python.Python.3.12` | `brew install python@3.12` | distro package |
| Node.js LTS (UI dev only) | `winget install OpenJS.NodeJS.LTS` | `brew install node` | distro package / nvm |
| Docker (test server) | Docker Desktop | Docker Desktop | Docker Engine |

## Backend

```sh
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev,trex]"
python -m pytest              # unit tests; no server needed
```

### The TRex client

The GUI uses the Python client that ships with every TRex release. It isn't vendored in this
repo (D-005). Set `TREX_CLIENT_PATH` to one of these:

- a TRex release directory (e.g. `v3.08/`), or
- the client exported from the test image with
  `python scripts/trex_test_server.py export-client`, which writes `.trex-client/`.

The client's Linux-only bundled `pyzmq`/`scapy` are replaced by the pip packages from the
`[trex]` extra, so it works on every OS (D-010).

## Test server (Docker) and integration tests

```sh
python scripts/trex_test_server.py build
python scripts/trex_test_server.py start
python scripts/trex_test_server.py export-client
cd backend
# Windows (PowerShell):  $env:TREX_SERVER="127.0.0.1"; $env:TREX_CLIENT_PATH="..\.trex-client"
# macOS/Linux:           export TREX_SERVER=127.0.0.1 TREX_CLIENT_PATH=../.trex-client
python -m pytest -m integration tests/integration
python ../scripts/trex_test_server.py stop
```

See [docker/trex-server/README.md](docker/trex-server/README.md). ARM64 hosts (Apple Silicon,
Windows on ARM) run the image under x86_64 emulation, and `start` sets that up.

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
# Windows (PowerShell): $env:E2E_TREX_HOST="127.0.0.1"; $env:E2E_PYTHON="..\backend\.venv\Scripts\python.exe"; $env:TREX_CLIENT_PATH="..\.trex-client"
# macOS/Linux:          export E2E_TREX_HOST=127.0.0.1 E2E_PYTHON=../backend/.venv/bin/python TREX_CLIENT_PATH=../.trex-client
npm run build && npm run e2e
```

> **Windows note:** run npm from a path with an upper-case drive letter (`C:\...`). Vitest can
> load modules twice when the shell's working directory is `c:\...`, and the tests then fail
> with `Cannot read properties of undefined (reading 'config')`.

## Contributing

Work is driven by GitHub Issues. Use Conventional Commits with `Refs #n` / `Fixes #n`, and CI
must be green on all three OSes.

## License

MIT. TRex itself is a separate project under its own license.

## Running the GUI

```sh
cd frontend && npm ci && npm run build && cd ..   # build the UI once
trex-gui --demo                 # simulated TRex, no server needed
trex-gui --client-path <TRex release or .trex-client>   # real server; connect from the UI
```

The bridge listens on `127.0.0.1:8765` by default and serves the UI there, with API docs at
`/api/docs`. To expose it to other machines, pass `--host 0.0.0.0 --allow-remote`; a bearer
token is then required (D-007).
