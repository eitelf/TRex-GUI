# TRex test server (Docker)

This image runs TRex v3.08 in software mode. A shared-memory (memif) link connects port 0 to
port 1. Thus port 1 receives all the packets that port 0 sends. Use this image only for API
tests and integration tests. Do not use it for performance tests. For more data, refer to
`DECISIONS.md` D-009.

To operate the image, use the helper script in the root of the repository:

```sh
python scripts/trex_test_server.py build          # build the image (downloads the v3.08 release)
python scripts/trex_test_server.py start          # start it, with the ports on 127.0.0.1:4500-4501
python scripts/trex_test_server.py export-client  # copy the applicable Python client to .trex-client/
python scripts/trex_test_server.py stop
```

**4 ports** (port-group tests, #21): With `TREX_PORTS=4`, the image uses `trex_cfg_4.yaml`.
This configuration has two memif pairs, 0↔1 and 2↔3. A second container can run together
with the first container on different host ports:

```sh
python scripts/trex_test_server.py start --name trex-gui-server4 --rpc-port 24501 --async-port 24500 --ports 4
python scripts/trex_test_server.py stop --name trex-gui-server4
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
