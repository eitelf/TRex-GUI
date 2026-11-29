# TRex test server (Docker)

This image runs TRex v3.08 in software mode. Ports 0 and 1 are connected by a shared-memory
(memif) link, so whatever port 0 sends, port 1 receives. It's for API and integration testing
only, not performance testing. See `DECISIONS.md` D-009.

The easiest way to use it is the cross-platform helper, from the repository root:

```sh
python scripts/trex_test_server.py build          # build the image (downloads the v3.08 release)
python scripts/trex_test_server.py start          # run it, with ports on 127.0.0.1:4500-4501
python scripts/trex_test_server.py export-client  # copy the matching Python client to .trex-client/
python scripts/trex_test_server.py stop
```

**4 ports** (port-group tests, #21): `TREX_PORTS=4` uses `trex_cfg_4.yaml`. It sets up two
memif pairs, 0↔1 and 2↔3. A second container can run next to the first on other host
ports:

```sh
python scripts/trex_test_server.py start --name trex-gui-server4 --rpc-port 24501 --async-port 24500 --ports 4
python scripts/trex_test_server.py stop --name trex-gui-server4
```

To run it by hand instead:

```sh
docker build -t trex-gui/trex-server:3.08 docker/trex-server
docker run --rm -d --name trex-gui-server --privileged \
  -p 127.0.0.1:4501:4501 -p 127.0.0.1:4500:4500 trex-gui/trex-server:3.08
```

`--privileged` is needed because TRex (DPDK) checks and configures the system at startup.

**ARM64 hosts** (Apple Silicon, Windows on ARM): TRex is x86_64 only. Register x86_64
emulation once per Docker restart with
`docker run --privileged --rm tonistiigi/binfmt --install amd64`.
The `start` command does this for you. Startup takes about 30 s under emulation.
