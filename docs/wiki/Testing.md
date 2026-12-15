# Testing

This page is for developers of the GUI. It describes the tests and the TRex test server.

## Unit and contract tests

The unit tests do not need TRex.

```sh
cd backend && python -m pytest              # backend, with the API contract of the UI
cd frontend && npm test && npm run lint && npm run typecheck && npm run build
```

`backend/tests/test_hostnet.py` also tests the host helper `deploy/linux/trex-host-netinfo`
(the parsers for NetworkManager, systemd-networkd and dhclient, and the JSON). Ruff checks the
helper too: `ruff check . ../deploy/linux/trex-host-netinfo` (in `backend`).

## TRex test server (Docker)

The test image runs TRex v3.08 in software mode. A shared-memory (memif) link connects port 0
to port 1. Thus port 1 receives all the packets that port 0 sends. Use this image only for API
tests and integration tests. Do not use it for performance tests (D-009).

```sh
python scripts/trex_test_server.py build          # build the image (downloads the v3.08 release)
python scripts/trex_test_server.py start          # start it, with the ports on 127.0.0.1:4500-4501
python scripts/trex_test_server.py export-client  # copy the applicable Python client to .trex-client/
python scripts/trex_test_server.py stop
```

To start the image manually, do these commands:

```sh
docker build -t trex-gui/trex-server:3.08 docker/trex-server
docker run --rm -d --name trex-gui-server --privileged \
  -p 127.0.0.1:4501:4501 -p 127.0.0.1:4500:4500 trex-gui/trex-server:3.08
```

The container must have `--privileged`, because TRex (DPDK) examines and configures the
system when it starts.

**ARM64 hosts:** TRex operates only on x86_64. After each Docker restart, set up the x86_64
emulation one time with `docker run --privileged --rm tonistiigi/binfmt --install amd64`.
The `start` command does this step for you. Under emulation, TRex starts in approximately
30 s.

## Integration tests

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

## End-to-end tests (browser)

The end-to-end tests use a real browser, the bridge and TRex. Start the Docker test server
before you run them:

```sh
npx playwright install chromium   # do this one time
export E2E_TREX_HOST=127.0.0.1 E2E_PYTHON=../backend/.venv/bin/python TREX_CLIENT_PATH=../.trex-client
npm run build && npm run e2e
```

The CI job also sets `E2E_TREX2`, `E2E_TREX_ASTF` and `E2E_TREX_DAEMON` for the second STL
server, the ASTF server and the server with the TRex daemon. Refer to
`.github/workflows/ci.yml`.

## Tests on a real TRex host

The Docker test server does not have real network cards. To test functions that need real
cards (for example the TRex config, LLDP/CDP on a switch, or af_packet ports), use a lab host
with TRex ([Install TRex](Install-TRex)):

- Use a separate clone of the repository and a separate venv (for example `~/dev/TRex-GUI`
  and `.venv-dev`). Do not change the installed GUI in `/opt/trex-gui`.
- Run the development GUI on a different port, with its own data directory:
  `trex-gui --host 127.0.0.1 --port 8081 --client-path /opt/trex/v3.08 --data-dir /tmp/guitest`.
- To test the daemon functions without an effect on the TRex of the lab, start a second
  daemon on a different port with its own files directory:
  `sudo python3 trex_server.py -p 8095 -t /opt/trex/v3.08 -f /tmp/trex_files_probe` (in
  `automation/trex_control_plane/server` of the release). Give the test TRex its own
  `prefix`, ZMQ ports and cores, and a veth pair as ports.
- To examine the host helper without a change on the host, do
  `python3 deploy/linux/trex-host-netinfo --print`. It shows the JSON and writes no file.
- Record the results of the live test in the decision (D-number) of the change.

## CI jobs

GitHub Actions runs these jobs at each push to `main` and for each pull request
(`.github/workflows/ci.yml`):

| Job | Function |
|---|---|
| backend | ruff, ruff format, unit tests |
| frontend | typecheck, lint, unit tests, build |
| integration | TRex v3.08 in Docker (STL with 2 and 4 ports, ASTF, daemon): integration and end-to-end tests |
| trex-client | the TRex client from the release and all example profiles |
| ptp | the PTP time reference with linuxptp on a veth pair |
| linux-install | steps 1 to 6 of [Install the GUI server](Install-GUI-Server) on Ubuntu, then a check of the service, ports 80/443 and the certificates |

The workflow `.github/workflows/wiki.yml` publishes `docs/wiki` to this wiki (D-040).
