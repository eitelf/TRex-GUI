# Decision Log

Architectural decisions, trade-offs, library choices and rejected alternatives.
**Read this file before starting any task.** Never silently drift from a decision: if new
work conflicts with an entry, either ask, or add a new entry that explicitly supersedes it
(`Supersedes D-xxx`) and mark the old one `Superseded by D-yyy`.

Status values: `Accepted` · `Proposed` (awaiting user confirmation) · `Superseded`.

---

## D-001 — Control TRex only through its official client APIs
- **Date:** 2026-11-29 · **Status:** Accepted (baseline rule from user)
- **Decision:** Every GUI action (connect, acquire/release ports, load/start/stop/update
  profiles, stats, latency, captures, errors) goes through TRex's official Python client
  APIs (`trex.stl.api.STLClient`, `trex.astf.api.ASTFClient`, shared base
  `trex.common.trex_client.TRexClient`), which speak JSON-RPC 2.0 over ZeroMQ
  (sync REQ port `4501`, async SUB port `4500`, `api_sync_v2` version handshake).
- **Allowed surface:** methods decorated with `@client_api(...)` in trex-core
  (`trex/common/trex_api_annotators.py`).
- **Forbidden:** the console `*_line(...)` methods (they parse CLI strings), screen-scraping
  `trex-console`/TUI output, and shelling out to TRex CLI tools when an API exists.
- **Enforcement:** a unit test / lint check that fails if the adapter calls any `*_line`
  method or `subprocess` for TRex control.
- **Rejected:** CLI scraping (fragile, unversioned, locale/format dependent).

## D-002 — Layered architecture: adapter ↔ service ↔ UI
- **Date:** 2026-11-29 · **Status:** Accepted (baseline rule from user)
- **Decision:** Strict separation:
  1. **Adapter layer** (`TrexAdapter` interface): the only code that imports the TRex
     client. Handles timeouts, retries, error mapping (`TRexError` → typed API errors) and
     returns validated DTOs (pydantic models).
  2. **Service/bridge layer**: local HTTP REST + WebSocket API exposing the adapter to the UI;
     owns session state and stats polling.
  3. **UI layer**: talks only to the bridge API, never to TRex directly.
- **Rationale:** each layer testable in isolation; a `FakeTrexAdapter` enables UI and
  service tests and demo mode without a TRex server.

## D-003 — Universal OS support (Linux, macOS, Windows) — superseded by D-024
- **Date:** 2026-11-29 · **Status:** Accepted (baseline rule from user)
- **Decision:** No OS-locked binaries or platform-only scripts. Use `pathlib`/platform-neutral
  APIs, no hardcoded paths, no unguarded shell commands, `.gitattributes` to normalise line
  endings (LF in repo). CI runs the test suite on `ubuntu-latest`, `macos-latest`,
  `windows-latest`. Setup/run docs cover all three OSes.
- **Note:** The TRex *server* itself is Linux-only (DPDK); only the GUI/client side must be
  cross-platform. The GUI connects to a remote or local TRex server over the network.

## D-004 — GitHub Issues-driven workflow
- **Date:** 2026-11-29 · **Status:** Accepted (baseline rule from user)
- **Decision:** Repo: `https://github.com/eitelf/TRex-GUI` (private). Before implementing,
  check relevant Issues; reference them in commits/PRs (`Refs #n`, `Fixes #n`); verify against
  acceptance criteria before closing; never push unverified/broken builds — run checks first
  and summarise what was verified against which issue.
- **Update 2026-11-29:** `gh` installed and authenticated; MVP issues #1–#12 created. Former blocker: `gh` not installed and the repo is
  private, so Issues cannot be read yet. Until `gh` is authenticated, proposed issues are kept
  in `ISSUES_BACKLOG.md` and nothing is pushed without user approval.

## D-005 — Licensing: keep MIT, do not vendor trex-core
- **Date:** 2026-11-29 · **Status:** Accepted "for now" by user 2026-11-29
- **Decision:** Keep the repo's MIT license. Do **not** vendor or redistribute trex-core
  client code; users point the GUI at their own TRex client package (shipped with every TRex
  release, `trex_client_v*.tar.gz` / `scripts/automation/trex_control_plane/interactive`).
  This avoids mixing trex-core's license terms into this repo.
- **To revisit:** if we want a one-click bundle that includes the client, add the required
  upstream license/NOTICE files first.

## D-006 — Proposed MVP stack: Python bridge + TypeScript web UI
- **Date:** 2026-11-29 · **Status:** Accepted by user 2026-11-29
- **Decision:**
  - **Backend bridge:** Python ≥3.10, FastAPI + Uvicorn, pydantic v2. Reason: the official
    TRex client is Python, so a Python bridge uses it directly and keeps API-version handshake
    and semantics correct.
  - **Frontend:** TypeScript + React + Vite, served as static files by the bridge →
    `trex-gui` command starts the bridge and opens the browser. Runs identically on all OSes.
  - **Concurrency:** the TRex client is synchronous and not thread-safe → one worker thread
    per connected session executes commands serially from a queue; a poller publishes stats
    (default 1 Hz) and async events to the UI over WebSocket.
  - **Packaging:** `pip`/`pipx`/`uv` installable package; optional Tauri desktop shell later.
- **Rejected alternatives:**
  - *Re-implement JSON-RPC/ZMQ in TypeScript:* duplicates the official client, risks API
    drift, loses profile loading (profiles are Python files). Rejected for MVP.
  - *Electron:* heavy, and still needs Python for the TRex client. Rejected.
  - *Qt/PySide desktop app:* fewer web-testing tools, more packaging work per OS. Rejected.
  - *Browser → ZMQ directly:* impossible (browsers can't open ZMQ sockets).

## D-007 — Bridge binds to localhost by default
- **Date:** 2026-11-29 · **Status:** Superseded by D-015 (2026-11-29)
- **Decision:** The bridge listens on `127.0.0.1` only by default; binding to other
  interfaces needs an explicit flag plus a token, because it can start real traffic on
  production lab equipment.

## D-008 — MVP scope: Stateless (STL) first — ASTF added by D-025
- **Date:** 2026-11-29 · **Status:** Accepted (user)
- **Decision:** MVP implements STL only (`STLClient`). ASTF, EMU, captures and TPG come
  later. The adapter interface is designed so an ASTF adapter can be added without changing
  the UI's session/port/stats contracts.
- **Impact:** backlog DRAFT-8 (ASTF) moved to post-MVP.

## D-009 — Target TRex v3.08 (latest); test server runs in Docker
- **Date:** 2026-11-29 · **Status:** Accepted (user: "latest version, no server, use docker")
- **Facts checked 2026-11-29:** latest release on `trex-tgn.cisco.com/trex/release/` is
  `v3.08`; the official `trexcisco/trex` Docker Hub image is stale (last pushed 2019, v2.x),
  so it is **rejected**.
- **Decision:** build our own test image (`docker/trex-server/`) from the official v3.08
  release tarball. TRex runs in interactive software mode (`-i --software`) over a veth pair
  bound via `--vdev=net_af_packet{0,1},iface=vethN` (documented "Linux interfaces" mode:
  no NIC/PCI, no hugepages, ~1 Mpps limit — enough for API tests). The container needs root
  inside it (raw sockets) and exposes 4501/4500.
- **The same tarball provides the STL Python client** used by the bridge in tests (D-005:
  not vendored in the repo, fetched at build/test time).
- **Caveat:** TRex docs only describe v2.x behaviour for this mode; the exact flags must be
  checked empirically against v3.08 and recorded here.
- **Local dev host note:** Docker Desktop on Windows uses a Linux VM, so the server
  container works on all three host OSes. CI runs it on `ubuntu-latest`.
- **Update 2026-11-29 (verified empirically):** port wiring changed from af_packet/veth to
  **memif** (`--vdev=net_memif0,role=server,...` and `net_memif1,role=client` on the same
  socket). Reasons: under x86_64 emulation on ARM64 hosts, af_packet fails
  (`PACKET_VERSION: Protocol not available`), whereas memif is pure userspace and gives a real
  port 0 → port 1 loopback. Verified flags for v3.08:
  `t-rex-64 -i --software -c 1 --iom 0 --cfg /etc/trex_cfg.yaml`, container `--privileged`.
  The official v3.08 build reports `version: v3.08, mode: STL, port_count: 2`.
- **ARM64 hosts:** TRex is x86_64-only. `scripts/trex_test_server.py` registers QEMU binfmt
  (`tonistiigi/binfmt --install amd64`) when needed. Startup takes ~35 s emulated; functional,
  not for performance.
- **Tooling:** `scripts/trex_test_server.py` (build/start/stop/logs/export-client) is the single
  cross-platform entry point used by developers and CI. It runs Docker only, never TRex.
- **Update 2026-11-29 (CI):** private-repo GitHub runners have 2 vCPUs, and TRex's default
  thread layout needs a third core (`EAL: core 2 unavailable`). The config sets
  `low_end: true`, which runs all threads on one core. Verified locally with
  `--cpuset-cpus=0,1`: 8/8 integration tests pass.

## D-010 — Load the official client with pip `pyzmq` + `scapy` (cross-platform client) — scapy part superseded by D-017
- **Date:** 2026-11-29 · **Status:** Accepted
- **Problem (verified on Windows ARM64):** the client's vendored `external_libs` are
  Linux-only. `pyzmq-ctypes` loads a bundled `libzmq.so`, and `scapy-2.4.3` fails to import on
  Windows (`cannot import name 'get_working_if'`).
- **Decision:** `trex_gui.adapter.trex_loader` lets TRex's own loader run, then removes only
  those two vendored paths and uses the pip packages from the `[trex]` extra (`pyzmq>=26`,
  `scapy>=2.6`; verified with pyzmq 27.3 and scapy 2.8.0). No TRex file is modified.
  The same approach is used on every OS, so behaviour is consistent everywhere.
- **Headless scapy:** scapy's route lookup is stubbed so `Ether()` without explicit MACs
  doesn't query the GUI host's NICs (this fails on Windows without Npcap). TRex fills the source
  MAC from the port configuration by default, so the GUI host's network settings are irrelevant.
- **Pitfall (fixed):** never import pip `zmq` before TRex's loader evicts it. Re-importing a
  C-extension package creates duplicate exception classes, so `except zmq.Again` stops matching
  and the subscriber thread kills the process. The loader checks with `find_spec` and restores
  already-loaded modules instead of re-importing them.
- **Rejected:** patching TRex sources (breaks on upgrade); running the bridge only in
  Linux/Docker (violates D-003); reimplementing the RPC protocol (see D-006).
- **Risk:** newer scapy versions may diverge from what TRex's packet builder expects. The
  integration tests (#11) cover building and transmitting a profile.

## D-011 — STL profiles are executable code
- **Date:** 2026-11-29 · **Status:** Accepted
- **Fact:** `STLClient.add_profile()` on a `.py` profile imports and executes that file inside
  the bridge process. This is how TRex works by design.
- **Consequence:** the bridge only loads profile files from the local filesystem chosen by the
  local user. It never accepts uploaded code from remote clients unless D-007's token-protected
  remote mode is enabled and the user opts in. This is noted in the UI and the docs.

## D-012 — Bridge API conventions — "one session per bridge" superseded by D-019
- **Date:** 2026-11-29 · **Status:** Accepted
- **One session per bridge process** (a single local user). Every adapter call runs on that
  session's single worker thread (`ThreadPoolExecutor(max_workers=1)`), and async handlers
  await it.
- **REST** under `/api/...`, with OpenAPI at `/api/openapi.json` and docs at `/api/docs`.
  Commands are `POST` and return `204`, getters are `GET`. Errors are
  `{"code", "message"}`, with `TrexGuiError.code` mapped to HTTP status: 409 for state or
  ownership problems, 422 for an invalid profile, 502 for server or connection failures, and
  504 for timeouts.
- **WebSocket** `/api/ws` pushes `hello`, `stats`, `ports` and `events` messages every
  `--stats-interval` seconds (default 1 s). The poller only polls while a client is connected.
  The bridge pops async events and keeps the last 500 for `GET /api/events`.
- **`trex-gui` CLI:** binds `127.0.0.1:8765`. A non-loopback bind requires `--allow-remote`
  and enforces a bearer token, generated if none is given (D-007). `--demo` uses the fake
  adapter. The built UI is served from `frontend/dist`, or from a packaged copy later.

## D-013 — UI architecture for the MVP views (#5 #6 #7)
- **Date:** 2026-11-29 · **Status:** Accepted
- **State:** plain React state in `App.tsx` with props down to the panels. There's no state
  library (Redux/Zustand); the app is small, and one owner of session, ports and selection
  keeps data flow obvious. Revisit if the telemetry views (#9) need shared caches.
- **Ports freshness:** the UI shows whichever port list is newer, REST (refreshed after every
  command) or the WebSocket push. This avoids copying props into state in effects
  (react-hooks lint).
- **API types** are hand-written in `frontend/src/api/types.ts`. Drift is caught by
  `backend/tests/test_frontend_contract.py`, which compares interface fields and error codes
  with the bridge's OpenAPI schema. Rejected: an OpenAPI code generator (one more toolchain
  for about 10 small types).
- **Action guards:** `lib/portRules.ts` mirrors the STL rules (acquired ports only; start
  needs streams; pause only while transmitting; etc.) to disable impossible actions, with a
  tooltip giving the reason. The server stays authoritative and its errors are shown.
- **Profiles are chosen by path**, resolved on the bridge host, not uploaded (D-011). The last
  10 paths are remembered in localStorage.
- **Distinct connection errors:** ZMQ connects lazily, so the STL adapter first does a plain
  TCP reachability check of the RPC port. Refused or DNS failure becomes `connection_failed`.
  No answer becomes `timeout`, as does TCP open with no RPC answer. A version mismatch keeps
  `api_version_mismatch`. The probe waits at least 5 s, because Windows retries SYNs to a
  closed port for about 2 s before reporting "refused".
- **Testing:** Vitest + Testing Library run the real components on a fake bridge (mocked
  `fetch` and WebSocket). Playwright e2e drives a real browser, the bridge and TRex in the CI
  integration job (`frontend/e2e`).

## D-014 — Telemetry dashboard and event log (#9 #10)
- **Date:** 2026-11-29 · **Status:** Accepted
- **Charts:** a small dependency-free SVG line chart (`LineChart.tsx`). No chart library
  (Recharts/uPlot); two time-series charts don't justify a dependency, and owning the SVG
  lets us follow the dataviz rules exactly:
  - one y-axis only; bit rate and packet rate are separate charts, never dual-axis
  - 2 px lines with a surface halo, so the overlapping TX/RX lines on a loopback stay visible
  - legend plus direct end labels, nudged apart when they collide
  - recessive grid; trimmed axis ticks
  - a crosshair that snaps to the nearest sample, with a tooltip listing every series
  - keyboard access (focus, arrow keys, Esc)
  - the per-port table doubles as the chart's table view
- **Colors:** TX = categorical slot 1 (blue), RX = slot 2 (orange), with separate light and
  dark steps. Checked with the dataviz validator against our surfaces (`#ffffff` and
  `#171b21`): all checks pass, with CVD ΔE 24.7 (light) / 26.8 (dark). Colors follow the
  entity (TX/RX), so changing the scope never repaints them.
- **History:** the WebSocket reducer keeps the last 600 samples (10 min at 1 Hz) in the
  browser. "Pause charts" freezes a snapshot of the history while tiles and tables stay
  live. The time axis follows server sample timestamps, not the browser clock.
- **Counters are exact** (thousands separators, never "1.2 M"); rates are scaled (kbps,
  Mpps).
- **pg_id stats:** `TrexAdapter.get_pgid_stats()` uses `get_active_pgids()` plus
  `get_pgid_stats(ids)` and sums per-port values (verified shape for TRex v3.08:
  `{metric: {port: v, "total": v}}`; latency in µs with a log-bucket histogram). The bridge
  pushes it as WebSocket `pgids` and serves `GET /api/stats/pgids`. Note: `total_max` stays 0
  until the first sampling window closes.
- **Event log:** the bridge is the single recorder. TRex async events, poller errors
  (`bridge`) and every failed API call (`api`, `[code] path: message`) get a unique `seq`,
  are kept in a 500-entry history (`GET /api/events`, `POST /api/events/clear`) and are pushed
  live. The UI merges history and pushes by `seq`, and adds only errors the bridge can't see
  (bridge unreachable, validation) as `ui` events. Clear uses a `seq` high-water mark plus
  clearing the bridge history. Event times are the client's receive time (TRex's own `ts` is
  also client-side and only to the second).

## D-015 — Serve on port 80, optional HTTPS on 443, no login (trusted lab)
- **Date:** 2026-11-29 · **Status:** Accepted (user) · **Supersedes D-007**
- **Decision (user):** the GUI is reachable from the network: by default it listens on
  `0.0.0.0:80` (HTTP). HTTPS on `443` is optional; it uses a custom certificate
  (`--tls-cert/--tls-key`) or, by default, a self-signed certificate generated on first
  start. When HTTPS is on, port 80 only redirects to HTTPS. There is **no login**: the GUI is
  meant for a trusted lab network.
- **Accepted risk:** anyone who can reach the host can control TRex (start traffic, take
  ports) and load `.py` profiles that already exist on the GUI host, which execute there
  (D-011). Mitigations are left to the deployment: firewall or VLAN, or `--host 127.0.0.1`.
  The optional `--token` stays available for scripted API clients; the web UI doesn't send
  one yet.
- **Privileged ports:** Linux needs root or `CAP_NET_BIND_SERVICE` for ports below 1024. The
  documented Linux install is a systemd service running as an unprivileged `trex-gui` user
  with `AmbientCapabilities=CAP_NET_BIND_SERVICE` (user choice). The CLI checks the bind
  before starting and explains the options if it fails. macOS (10.14+) and Windows need no
  special rights.
- **Self-signed certificate:** ECDSA P-256, SANs for localhost, 127.0.0.1, ::1 and the host
  name/FQDN (plus `--tls-san` extras), valid 3 years and regenerated when it's within 30 days
  of expiry. It's stored in the data directory: `--data-dir`, `$TREX_GUI_DATA_DIR`, systemd's
  `$STATE_DIRECTORY` (`/var/lib/trex-gui`), or the per-user data directory. Uses the
  `cryptography` package (wheels for all OSes); the key file is mode 0600.
- **Configuration:** every CLI option has a `TREX_GUI_*` environment variable, so the systemd
  unit reads `/etc/trex-gui/trex-gui.env`.
- **Rejected:** a reverse proxy (nginx/caddy) as the only way to get 80/443 (more moving
  parts for a lab tool; it's still possible); running as root (unnecessary with the
  capability); a login token (user chose a trusted lab).
- **Update 2026-11-29:** a missing or invalid `TREX_CLIENT_PATH` now returns the typed
  `client_not_found` error (HTTP 503, with a UI hint) instead of a generic 500. Found while
  writing the Linux install verification.
- **Install note:** `pip install --prefer-binary` everywhere in the docs. Windows ARM64 may
  otherwise try to build a newest `cryptography` release from source (Rust); 46.x ships a
  `win_arm64` wheel.
- **Verification:** `scripts/readme_linux_steps.py` extracts the README's Linux steps 1–6 and CI
  job `linux-install` runs them on an Ubuntu runner with systemd. `deploy/linux/verify-install.sh`
  then checks the service user, the capabilities (only CAP_NET_BIND_SERVICE), HTTP on 80,
  HTTPS on 443, the 308 redirect, and the self-signed and custom certificates. This stops the
  README from drifting.

## D-016 — Permanent local demo container "TRex-Demo" (#14)
- **Date:** 2026-11-29 · **Status:** Accepted (user asked for a permanent local Docker named TRex-Demo)
- **Decision:** one container, `TRex-Demo`, runs **both** the TRex v3.08 server (same setup as
  D-009: software mode, memif loopback 0↔1, low_end) and the GUI, preconfigured with
  `TREX_CLIENT_PATH=/opt/trex`. The GUI's default connection (127.0.0.1:4501) reaches TRex in
  the same container. It's built from `docker/trex-server` plus a GUI venv, with the UI built
  natively in a Node stage. Managed with `docker/demo/compose.yaml` (project `trex-demo`) and
  `scripts/trex_demo.py`.
- **Permanent:** `restart: unless-stopped`. If TRex or the GUI exits, the entrypoint stops the
  container so Docker restarts both together. On ARM64 hosts a tiny `TRex-Demo-binfmt`
  container (`restart: always`, tonistiigi/binfmt pinned by digest, qemu 10.2.3) re-registers
  x86_64 emulation at every Docker start; that registration is lost on each Docker restart.
  Requires Docker Desktop to start with the OS (Settings → General → "Start Docker Desktop
  when you sign in").
- **Exposure:** GUI ports default to **127.0.0.1** on the host (a personal laptop moves
  between networks, and there's no login, D-015). Set `TREX_DEMO_BIND=0.0.0.0` in
  `docker/demo/.env` for demos to others. TRex RPC 4501/4500 are published on 127.0.0.1 only,
  so local tools/tests can use the demo TRex (`TREX_SERVER=127.0.0.1`). They conflict with the
  test-server container, so run one at a time.
- **Profiles:** TRex examples at `/opt/trex/stl/`, GUI test profiles at
  `/opt/trex-gui/profiles/`, your own via the bind-mounted `docker/demo/profiles` → `/profiles`
  (git-ignored). The self-signed certificate persists in the `trex-demo-data` volume.
- **Rejected:** two containers (TRex + GUI) linked over a network (more moving parts for a
  personal demo; the user asked for one Docker); running the GUI natively on Windows as a
  service (not "a docker"; the native GUI is still available for development).
- **Update 2026-11-29 (verified):** Docker Desktop 29.9 on Windows ARM64 now registers its own
  `qemu-x86_64` handler. Once it came up **without** the P (preserve-argv0) flag (`OCF`) and
  broke Ubuntu x86_64 images: `bash` ran as `locale-check` and TRex-Demo restart-looped with no
  logs. After a later Docker restart it came up with `POCF` and worked. The keeper
  (`docker/demo/binfmt/keep-binfmt.sh`) therefore checks every 60 s, removes x86_64 handlers
  that lack `P`, and registers tonistiigi's handler only if none is left. Verified: build, a
  traffic check (TRex example `udp_1pkt_simple.py` sent and received through the GUI API), and
  automatic recovery after `docker desktop restart`. Not verifiable from here: a full Windows
  reboot. It needs Docker Desktop's "Start when you sign in" (currently off on this machine).

## D-017 — Use TRex's own (patched) scapy everywhere; profile library of TRex examples (#15)
- **Date:** 2026-11-29 · **Status:** Accepted · **Supersedes the scapy part of D-010**
- **Finding (verified):** loading all 113 TRex v3.08 example profiles with `add_profile`
  against TRex: with pip scapy 2.8 (D-010) **58 loaded and 55 failed**. The failures were
  every field-engine profile (`AttributeError: _offset`) and every pcap profile
  (`RawPcapReader.read_all`). TRex's `external_libs/scapy-2.4.3` is a **Cisco-patched fork**
  (`Packet._offset`, `dump_offsets()`, `RawPcapReader.read_all`) that the client depends on.
  The fork stripped scapy's Windows support (`scapy.arch` exports nothing on Windows).
- **Decision:** keep TRex's scapy on all OSes (the loader asserts it). On non-Linux hosts, fill
  the missing `scapy.arch` functions with inert "no local interfaces" stubs (`get_working_if`,
  `read_routes*`, `in6_getifaddr`, `get_if_raw_*`, …). TRex only builds packets in the
  client; sending and sniffing happen on the server. Keep the headless route stub, now applied
  to the `Route`/`Route6` classes. Only `pyzmq` is still swapped for the pip package. pip
  `scapy` is dropped from the `[trex]` extra.
- **Result:** 111/113 examples compile offline on Windows, and **108/113 load on real TRex**
  from Windows. The 5 that remain need things this setup lacks or aren't stream profiles:
  `imix_wlc` (required tunables + WLC plugin), `tpg_tags_conf` (TPG tag config), `tpg_*`
  (TPG must be enabled on the port), and `..._ieee_1588` (needs NIC support).
- **Guard:** profiles can call `argparse`/`sys.exit` (e.g. missing required tunables). The
  adapter turns `SystemExit` into `invalid_profile` so it can never take the bridge down.
- **Profile library:** the bridge lists `stl/` of the TRex release that provides the client
  (`TREX_CLIENT_PATH`, found automatically) plus `--profile-dir`/`TREX_GUI_PROFILE_DIRS`
  folders, at `GET /api/profiles`. Python profiles are analyzed **statically** with `ast`
  (register() present, docstring/comment description, argparse tunables with default, type,
  choices and required) and are **never executed to be listed** (D-011). Results are cached
  per file by mtime and size (115 files: 48 ms cold, 2 ms cached). It's a filesystem listing,
  not TRex control, so it lives in the service layer, not the adapter.
- **UI:** a searchable library (source filter, groups by source › folder, native
  `<select size>` listbox for accessibility) above the path field. Picking a profile fills
  the path and shows its tunables, with "insert defaults". Typing any path still works.
- **Getting the client and examples on any OS:** `scripts/fetch_trex_client.py` downloads the
  release with retries and HTTP range resume (the server is slow and dropped a 270 MB stream
  once) and extracts `interactive`, `external_libs` and `stl` (about 26 MB). CI job
  `trex-client` runs it on Ubuntu, macOS and Windows (cached) and compiles every example
  there.
- **Update 2026-11-29 (CI):** the Ubuntu runner's system Python is now **3.14**. Python 3.13
  removed `cgi`, which TRex's scapy fork imports (only `cgi.escape`, for an IPython prompt).
  The loader registers a minimal `cgi` shim when it's missing. All examples then compile on
  3.14 (checked in a `python:3.14` container). The `trex-client` CI job now runs on Python
  3.10 and 3.14 on all three OSes.

## D-018 — Stop any running traffic; UI split into pages (#16, #17)
- **Date:** 2026-11-29 · **Status:** Accepted (user requests)
- **Stop (#16), verified on TRex v3.08:** a session sees other clients' ports (state and
  owner), but TRex accepts `stop` only from the owner (`must be acquired`, now mapped to
  `port_not_acquired`). So `stop(ports, force=True)` takes over the ports this session doesn't
  own (force-acquire), stops all of them, and **releases the taken-over ports again**. They
  end up unowned, so nobody stays blocked by the GUI, and the previous owner can re-acquire.
  The UI enables Stop whenever any port on the server is transmitting or paused, whatever the
  ownership or selection. There's a global **"■ Stop traffic (n ports)"** button in the header
  on every page, and the Traffic page Stop works on the selected running ports. A takeover
  needs a confirmation naming the owners (same safety level as force acquire).
- **Known limitation:** TRex only shares stream lists with a port's owner, so a foreign
  running port shows "?" streams instead of a wrong 0.
- **Pages (#17):** Server (connection, server info), Traffic (ports, profile library,
  transmit), Telemetry, Logs. Hash routes (`#/server` …) via `useSyncExternalStore`. They need
  no server rewrites (static serving, any path or port), and bookmarks, reload and back/forward
  work. Live data (WebSocket, chart history, events) stays in `App`, so switching pages loses
  nothing. Only page-local view state (e.g. chart pause, filters) resets. Focus moves to the
  main region on page change, `aria-current` marks the tab, the document title names the page,
  and the Logs tab shows the error count. Pages that need a connection link to Server.
  Rejected: react-router (a dependency for 4 static routes); path-based routes (they'd need
  SPA rewrites in the bridge and any proxy).

## D-019 — Server database and central dashboard for several TRex servers (#18)
- **Date:** 2026-11-29 · **Status:** Accepted · **Supersedes D-012's "one session per bridge"**
- **User decisions:** the server list is stored **on the GUI server** (shared by everyone using
  this GUI), and the header Stop acts on the **servers shown**.
- **Server database:** `servers.json` in the data directory (`--data-dir`, systemd
  `/var/lib/trex-gui`, per-user data dir otherwise; demo mode uses `servers-demo.json`). Entries
  have a unique human **name** (case-insensitive), address and ports, user, timeout,
  `created_at` and **`last_connected_at`**. Writes are atomic (temp file + `os.replace`). A
  corrupt file is moved aside (`servers.broken-<ts>.json`) instead of crashing. JSON over
  SQLite: tens of entries, human-readable, no dependency. `--seed-server` /
  `TREX_GUI_SEED_SERVERS` fill an empty database (TRex-Demo adds its own TRex).
- **Concurrency:** a `SessionManager` holds one `Session` (adapter + its own worker thread) per
  connected server, so a slow or stuck TRex can't block the others. The poller polls all
  servers concurrently. Verified with two TRex v3.08 servers at the same time (integration
  test with `TREX_SERVER2`, and e2e).
- **API:** `GET/POST /api/servers`, `PUT/DELETE /api/servers/{id}`, `POST …/{id}/connect`
  (sets last connected) and `…/disconnect`, and every TRex operation under
  `/api/servers/{id}/…`. The old `/api/session*`, `/api/ports`, … routes are **removed** (the
  UI and tests moved with them). WebSocket `stats`/`ports`/`pgids` messages carry `server`,
  and a `servers` message is pushed on every database or connection change so all browsers
  stay in sync. Events carry `server` (null = bridge-wide). New error codes:
  `server_not_found` (404) and `name_conflict` (409). Deleting a connected entry disconnects
  it first, which stops this GUI's traffic and releases its ports, like Disconnect.
- **UI:** the Server page manages the database (table with last connected and status;
  add/edit forms; delete with confirmation; connect/disconnect with the distinct errors from
  #5) and shows details of the servers shown. Every page shows **one server by default**: the
  header "Server shown" select lists connected servers, and a newly connected server becomes
  the shown one. **"Multiple servers"** picks several, shown as stacked sections on Traffic
  and side by side on Telemetry; at least one stays selected. This view preference is
  per-browser (localStorage). Logs show a Server column and only the servers shown, plus
  bridge-wide events; "All servers" lifts that filter. With nothing connected, all events show
  (e.g. failed connection attempts). The header Stop covers running ports on the servers
  shown, and the takeover dialog names server and port.
- **Accepted risk (D-015):** no login, so anyone who can reach the GUI can add, edit or delete
  entries and connect to any listed TRex.
- **Rejected:** a per-browser server list (not central); one bridge per TRex (no shared
  dashboard); a shared worker thread for all servers (one slow server would stall the rest).

## D-020 — Telemetry grouped into labeled cards; one chart line per port (#20)
- **Date:** 2026-11-29 · **Status:** Accepted (user request)
- **Cards, each with a title and a one-line note on what the data is and where it comes from:**
  - **Server totals**, with groups *Throughput* (TX/RX rate L1 plus pps and L2) and *Load &
    errors* (CPU, RX drop rate / queue full, TX/RX errors);
  - **Rates over time** (the charts plus their own controls: Ports, Measure, Window, Pause);
  - **Per-port counters** (exact table; *Clear counters* sits with what it clears);
  - **Per-stream statistics (pg_id)** (flow and latency tables).
- **Charts:** the default scope is **"All ports (one line each)"**: two charts, *Transmitted (TX)
  by port* and *Received (RX) by port*, one line per port. The alternative, putting TX and RX
  of every port in one chart, was rejected: 2×N lines can't be read. "Total of all ports" and
  "Port N" keep TX vs RX in one chart. The **Measure** select (L1 bits / L2 bits / packets)
  replaces showing bit and packet rate charts side by side, so a server shows at most two
  charts at once.
- **Colors:** the 8-slot categorical palette in fixed order, light and dark steps, and the
  **color follows the port** (port order, never rank). Validated against our surfaces with the
  dataviz validator: all checks pass in both modes (worst adjacent CVD ΔE 9.1 light, 8.4 dark).
  Light mode has 3 slots (aqua, yellow, magenta) below 3:1 contrast, so the relief rule
  applies: the legend is always shown, direct end labels appear for up to 4 lines, the
  tooltip lists every line, and the per-port table is the table view, with matching color
  swatches. More than 8 ports fold into a neutral "Other ports" line; a 9th color is never
  generated.

## D-021 — Traffic runs on port groups (source + destination), stored with the server (#21)
- **Date:** 2026-11-29 · **Status:** Accepted (user request and answers)
- **Model:** a port group is `{name, src, dst, bidirectional}`. TRex tests always use a pair,
  so the GUI has no single-port traffic: the Traffic Profile page shows one traffic card per
  group, and every action (load, start, pause, resume, update, remove streams) works on the
  group. Stop works on any running port of the group, owned or not (D-018).
- **Defaults:** TRex's own pairs 0↔1, 2↔3, …, named "Ports 0↔1" etc., both directions. Groups
  can be freely defined (any source and destination). Each port is in at most one group,
  names are unique, and src ≠ dst. The bridge enforces this (`invalid_port_group`, HTTP 422);
  the UI checks the same rules before saving. A port that isn't in any group can't send.
- **Direction:** chosen per group. *Both directions* (the default): source and destination
  both send. *One direction*: only the source sends and the destination only receives.
- **Profile direction:** the TRex console loads a profile per port with
  `direction = port_id % 2`. The GUI loads it per port with a **role-based** direction: the
  source gets 0 (forward) and the destination gets 1 (reverse), whatever their port numbers.
  `STLProfile.load(path, direction, port_id, **tunables)` is called once per port, then
  `add_streams(…, ports=[port])`; when nothing is given, `ProfileRequest.directions` falls
  back to the console rule. If any port's profile fails to build, nothing is added (no
  half-loaded group). Verified on TRex v3.08 with imix's field-engine ranges: source
  16.0.0.x→48.0.0.x and destination reversed, also for group 3→2.
- **Storage:** groups are kept with the server entry in `servers.json` on the GUI server
  (`port_groups`, `null` = TRex's pairs), set via `PUT /api/servers/{id}/port-groups`, and
  sent to every client. `effective_port_groups` in the server state is what the UI uses.
- **Tests:** a 4-port test image (`TREX_PORTS=4`, two memif pairs) runs in CI next to the
  2-port ones: integration (`TREX_SERVER4`) and e2e (`E2E_TREX4`) run two groups with
  different profiles at the same time.
- **Rejected:** per-browser groups (not central); a port in several groups (ownership and
  stop would conflict); keeping the port-number rule `port_id % 2` for custom groups (with
  group 3→2 the source would send the reverse direction).

## D-022 — Port groups of several pairs; counters split by quantity; 4-port demo (#22, #23, #24)
- **Date:** 2026-12-01 · **Status:** Accepted (user answers). Extends D-021.
- **#23, several ports per group:** `src` and `dst` are now **lists of the same length**,
  paired **by order** (`src[i]` → `dst[i]`; user's choice over explicit pair objects). A
  group has at least one pair. A port appears at most once in a group and in at most one
  group. One profile runs on the whole group: sources get direction 0, destinations get 1.
  The editor works in pair rows, so the counts can't get uneven; the last pair of a group
  can't be removed, and the bridge rejects empty or uneven lists (HTTP 422). Single ports in
  `servers.json` written by #21 are read as one-element lists. Groups stay **per server**.
  The ports table shows each port's group and role ("source → 1", "destination ← 0"), and
  the group list shows the sources, destinations and pairs.
- **#22, counters:** the per-port counters table is split into six small tables (packet
  rate, L1 bit rate with TX utilization, L2 bit rate, packets, bytes, error counters). Each
  table has Port | TX | RX, so the matching TX and RX values sit side by side.
- **#24, multiple streams:** user confirmed this is covered by #21: each group has its own
  traffic card and runs its own profile at the same time as the others. TRex-Demo now
  defaults to **4 ports** (`TREX_DEMO_PORTS`, 2 or 4) so this can be tried locally.
- **Rejected:** explicit pair objects in the API (the order-based lists were chosen); one
  wide counter table with column groups (still too much per row).

## D-023 — Port names, LLDP/CDP discovery per port, direct group rename (#25, #26, #27)
- **Date:** 2026-12-01 · **Status:** Accepted (user request; per-port switch chosen by user)
- **#25:** the ports table has separate **Group** and **Role** columns. Ports can be **named**.
  Names are stored per server in `port_settings` (`{port: {name, discovery}}`, with
  defaults left out) and shown in the ports table, port groups, traffic cards and in our
  LLDP port description. API: `PUT /api/servers/{id}/ports/{port}/settings` (only the
  fields given change).
- **#26, LLDP/CDP:** a **per-port switch**, saved with the server, off by default. Only via
  `@client_api` methods (D-001):
  - `set_service_mode(filtered=True, mask=NO_TCP_UDP)`: only non-TCP/UDP frames reach
    TRex's CPU, so test traffic keeps running. Verified on v3.08: traffic runs while
    discovery is on.
  - One `start_capture(rx_ports, mode="cyclic", bpf_filter="ether proto 0x88cc or ether dst
    01:00:0c:cc:cc:cc")`, read with `fetch_capture_packets`.
  - Our advertisements go out every 30 s via `push_packets` with
    `PacketBuffer(port_src=False, port_dst=False)`. Raw bytes would get the port's
    destination MAC and break the LLDP/CDP multicast address (found on v3.08).
  - Frames are built and parsed by our own small codec (`trex_gui/discovery.py`). TRex's
    scapy fork can't build its LLDP layer (`do_build` signature clash).
  - We advertise: chassis = port MAC, port id "Port N", port description = the manual name,
    system name = the server's name in the GUI. CDP platform "TRex".
  - Neighbors expire after their TTL.
  - A bridge tick (every 2 s, also with no browser open) keeps each server's ports in line
    with the switches. It checks the real port and capture state, so a reset (which removes
    captures and service mode) or a release heals by itself. Switching off stops the capture
    first; TRex won't leave service mode while a capture uses the port. Ports this GUI
    doesn't own show "acquire the port to run discovery". Side effect, documented: the
    discovery frames count in the port counters.
- **#27:** groups can be **renamed directly** in the group list (same validation as the
  editor).
- **Rejected:** discovery on all owned ports automatically (test counters would always
  include the frames; user chose the per-port switch); scapy's LLDP/CDP layers (broken
  build in the fork); full service mode (slows the data plane).

## D-024 — Linux-only GUI server; no multi-OS support (supersedes D-003)
- **Date:** 2026-12-01 · **Status:** Accepted (user: "forget about multi OS support, it's a
  web application and runs in every browser")
- **Decision:** the UI is a web app and works in any current browser on any OS. The GUI
  server (the bridge) is supported on **Linux** only, like TRex itself: installed as a
  systemd service or run in Docker (TRex-Demo). The docs describe Linux only.
- **CI:** the backend, frontend and TRex-client jobs run on `ubuntu-latest` only (was Ubuntu,
  macOS and Windows: 18 jobs, now 7). The Python versions stay (3.10 and 3.13/3.14).
- **Code:** the existing compatibility shims for non-Linux hosts (scapy arch stubs, D-017;
  drive-letter-safe paths) stay. Removing them would cost work and gain nothing, and they
  keep local development on a Windows machine possible. They are no longer tested or
  promised. No new work goes into non-Linux hosts.
- **Issue #12** (cross-platform install docs) is closed as no longer needed; the Linux
  install is documented and tested in CI.
- **Rejected:** stripping the non-Linux code paths now (work and risk for no user benefit).

## D-025 — ASTF (Advanced Stateful) support (#8)
- **Date:** 2026-12-01 · **Status:** Accepted (user: "go on with #8"; demo with a second TRex
  chosen by the user). Extends D-008.
- **Mode on connect:** one TRex runs either STL or ASTF. The bridge connects with the STL
  client first. An ASTF server answers "RPC configuration mismatch - server RPC
  configuration: 'ASTF'" (verified on v3.08), which becomes `ServerModeError`, and the
  session manager connects again with the ASTF adapter. Nothing to configure per server;
  `ServerInfo.mode` tells the UI.
- **ASTF adapter** (`adapter/astf.py`, official `ASTFClient`, `@client_api` only, D-001): it
  shares connection, ports, port stats and events with the STL adapter. ASTF works on the
  whole server:
  - acquire/release/reset take all ports;
  - one profile is loaded (`load_profile(path, tunables)`; the client turns the dict into
    argparse `--key value`) and cleared with `clear_profile`;
  - `start(mult, duration, nc, latency_pps, ipv6)`, `stop` (takeover with force, like #16),
    `update(mult)`. Multipliers are numbers that scale the profile's connections/s.
  - There is no pause.
  - Clearing a profile doesn't use the client's blocking `clear_profile`. That call first
    waits to *see* a transient state, and it hung for good when TRex went from loaded to
    idle too fast (hit in e2e on v3.08). The adapter sends without blocking and waits for
    "idle" itself, at most 30 s, then reports a timeout.
  - Port state comes from the profile state: syncing port info resets ASTF port objects to
    idle even while traffic runs (found on v3.08).
- **Telemetry:** the per-port stats stay the same. `GET /api/servers/{id}/astf/stats` and
  the WebSocket message `astf` carry the client/server flow counters (active and
  established flows, connections opened/accepted, closed, bytes, L7 rates, non-zero
  error/drop counters by TRex name), connections/s, and latency per port (min/avg/max,
  jitter, sequence errors, histogram) when Start sets a latency rate.
- **UI:** an ASTF server gets an *ASTF traffic* card instead of port groups. The ports table
  shows client side (even ports) and server side (odd ports). The profile library shows
  only profiles for the server's mode. Each profile has a `mode`, taken from TRex's
  `stl/`/`astf/` folders or detected from the code. In Telemetry, *Flows (ASTF)* and
  *Latency (ASTF)* replace the pg_id card. The header badge and server titles show the
  mode. LLDP/CDP (#26) was STL-only at first; ASTF followed with D-026.
- **Files:** ASTF profiles read pcaps from `../avl/` and `../cap2/` relative to the profile.
  The client export and the fetch script now include `astf/`, `avl/` and `cap2/`.
- **Tests:** an ASTF TRex container (`trex_test_server.py start --mode astf`) runs in CI.
  Integration and e2e run http_simple with HTTP flows, latency, update, stop and clear. The
  simulated `FakeAstfAdapter` (host name containing "astf") covers the API and demo mode.
- **Demo:** `TRex-Demo-ASTF`, a second container from the test image in ASTF mode, is
  seeded as "TRex-Demo ASTF". Seed servers are now added when no entry has that name, so
  existing demo databases get it too.
- **Rejected:** a manual STL/ASTF setting per server (the server knows its mode);
  restarting one TRex to switch modes (the user chose a second TRex for the demo); mixing
  ASTF options into the STL start request (separate `/astf/start`).

## D-026 — LLDP/CDP on ASTF servers; ASTF stats without acquired ports (#28, #29)
- **Date:** 2026-12-01 · **Status:** Accepted (user request; bug report)
- **#28 (bug):** the ASTF client's `get_stats()` without ports uses the *acquired* ports.
  Right after connecting that's none, so the poller logged "action requires at least one
  port" every second. The adapter now asks for all ports, as the STL path already did.
- **#29:** the LLDP/CDP switch (D-023) works on ASTF servers with the same code. Two
  differences, both verified on v3.08:
  - The ASTF API module doesn't export `PacketBuffer`, so it comes from
    `trex.common.trex_client`, which works for both modes.
  - ASTF switches service mode for the **whole server** (one RPC; the port list is
    ignored). Switching discovery on for one ASTF port puts all ports into filtered mode,
    which only sends non-TCP/UDP frames to the CPU, so test traffic keeps running.
    Capture and advertising still happen only on the switched ports. The mode is left
    only when the *last* discovery port is switched off, and only if discovery set it.
    Verified: HTTP flows run while discovery is on.
- **Fast start (both modes):** after discovery (re)starts on a port, it sends 4
  advertisements 1 s apart (one per bridge tick), then one every 30 s (802.1AB txFast /
  msgFastTx). One lost frame no longer hides a port for 30 s.
- **Test-image artifact:** after ASTF traffic, the emulated memif link of the Docker test
  image can keep replaying old frames into port 0 (hundreds of thousands per second while
  idle, nothing sent). Neighbors from earlier runs then reappear until their TTL ends, and
  new frames can be dropped. Real NICs aren't affected. Tests therefore:
  - accept other neighbors and look for this run's peer;
  - run the ASTF discovery checks on a fresh link (first in the integration file; CI
    restarts the ASTF container before e2e).
  For TRex-Demo-ASTF: `docker restart TRex-Demo-ASTF` clears it.
- **Rejected:** per-port service mode on ASTF (not possible, the server switches all
  ports); a longer test wait instead of fresh links (the replay can drop frames for
  minutes).

## D-027 — Start/stop TRex and choose STL or ASTF through TRex's daemon (#30)
- **Date:** 2026-12-02 · **Status:** Accepted (user: daemon over SSH; one switchable demo TRex)
- **Mechanism:** TRex's official `trex_daemon_server` runs on the TRex host (JSON-RPC, port
  8090, part of every release). The bridge talks to it with the release's own client,
  `trex_stf_lib.trex_client.CTRexClient`, loaded from TREX_CLIENT_PATH (`stf/` next to
  `interactive/`; export and fetch scripts include it). It uses:
  - `start_stateless(**options)` to start `t-rex-64 -i --iom 0 <options> --no-key`
    (`start_astf` = `astf=True`);
  - `force_kill(confirm=False)` to stop;
  - `get_running_status`, `get_trex_cmds`, `get_trex_version` and `get_trex_log`.
  Nothing else runs on the host, and the GUI stores no credentials (D-001: API only).
- **State:** `is_running()` sometimes answers False for interactive TRex on v3.08, so
  running = the daemon's state is Running/Starting or a TRex process exists. The mode
  comes from the running command line (`--astf`).
- **Per entry:** optional `daemon` settings: port, default mode, `--cfg`, `-c`,
  `--software`, more arguments. The daemon runs as root, so `cfg` and the arguments allow
  only `[A-Za-z0-9_=.,:/@+ -]` and no `..`. The daemon also splits the command without a
  shell. The bridge keeps each managed server's last status (`daemon_status` in the
  server list), refreshes it every 5 s while a browser is open, and on every action.
- **API:** `GET /api/servers/{id}/daemon` (state), `POST .../daemon/start` `{mode, connect}`
  (default: the entry's mode, then connect with retries for up to 30 s, since TRex answers
  RPC a moment after the daemon says running), `POST .../daemon/stop` (this GUI
  disconnects first, then TRex is stopped for everyone), `GET .../daemon/log`. Errors:
  `daemon_unreachable`, `daemon_error` (e.g. "already running"). Start/stop go to the
  event log.
- **UI:** the server form has a *TRex daemon* section. The server list has a *TRex*
  column, *Start STL* / *Start ASTF* (the entry's default first), *Stop TRex* (confirmed)
  and *TRex log*.
- **Store fix:** `ServerStore.update` validates the merged entry again. `model_copy(update=)`
  had left nested settings as plain dicts.
- **Demo:** TRex-Demo runs the daemon and the GUI; TRex starts in STL or ASTF from the GUI
  (4-port config, software mode, 1 core). The separate TRex-Demo-ASTF container (D-025) is
  gone. Seed entries can carry daemon settings (`NAME=HOST|daemon=8090,mode=STL,cfg=...,
  cores=1,software`) and fill them into an existing entry of that name.
- **Tests:** CI runs a daemon container (`trex_test_server.py start --daemon`) with TRex
  stopped. Integration and e2e: saved while stopped, connect fails, Start STL -> connected
  STL, Stop, Start ASTF -> connected ASTF, log, Stop. The simulated `FakeDaemon` covers the
  API and demo mode.
- **Rejected:** SSH from the GUI (credentials on the GUI server, CLI control); an own agent
  on the TRex host (the release already has one).

## D-028 — Test recordings and PDF reports on the GUI server (#31)
- **Date:** 2026-12-02 · **Status:** Accepted (user: a Record button; PDFs kept on the GUI
  server)
- **Recording:** `POST /api/servers/{id}/recording {title, note}` -> one recording per
  server.
  - At the start it takes the setup: server, TRex info, ports (link, MAC, LLDP/CDP
    neighbors), effective port groups, port names.
  - Every second the poller then adds a sample (port counters, port state, pg_id stats,
    ASTF stats). It also polls without a browser when a recording runs. Samples are timed
    by the stats' own timestamp.
  - The server's events (via a hub listener) and the traffic actions taken through the API
    (profile + tunables + directions, start/rate/stop/pause/resume, ASTF start, clear
    counters) are recorded with their parameters.
  - Stop (`.../recording/stop`) or a disconnect/TRex stop ends it. It also ends after 24 h.
- **Analysis** (`reports/analysis.py`, pure functions):
  - Directions come from the port groups (src[i] -> dst[i], plus reverse when
    bidirectional). Per interval: sent = Δopackets(src), received = Δipackets(dst).
  - An **outage** is consecutive intervals with received < 90 % of sent.
  - **Convergence time is loss-derived (RFC 6412)**: lost ÷ send rate. That gives ms
    resolution from 1 s samples; the window itself is 1 s coarse.
  - Intervals in which counters went back (Clear counters) are skipped and counted.
  - pg_id streams: loss from the flow counters only once they are final: two readings
    after the stream stopped with identical TX and RX. TRex reads a stream's TX and RX at
    slightly different moments, and RX lags the stop by a fraction of a second. A clean
    run showed a "convergence" of 242–244 ms before this rule (locally, then in CI with
    one reading after the stop). Stopping a recording takes two final readings 1 s apart,
    so streams that were just stopped settle; otherwise the report says "still sending".
    Even then, TRex `--software` flow statistics can count fewer RX than the port counters
    (CI: 0 lost on the ports, ~190 "lost" in the stream). So the summary's lost packets,
    outages and **convergence come from the port counters per direction only**; stream
    loss stays in the streams table as TRex's flow counters. Latency
    (min/avg/max incl. the per-second max), jitter, dropped/out-of-order/duplicates come
    from the latency streams. ASTF: connections, max active flows and cps, error counters,
    latency.
- **PDF** (`reports/pdf.py`, ReportLab, BSD): A4 with summary, setup, neighbors, actions,
  loss and convergence per direction, an outage table, one sent-vs-received chart per
  direction, a pg_id table and latency chart, ASTF, port counters, link changes, events and
  the method.
  - Charts follow D-020: the validated palette (re-run against white: passes; contrast WARN
    relieved by legend + end labels + the tables), colour follows the port, one y-axis,
    neutral outage bands (status colours reserved), the first line wider where lines
    coincide.
  - Rates in the charts come from the same counter deltas as the tables.
  - Font: Bitstream Vera (bundled with ReportLab), embedded; arrows become `-> <->`;
    glyphs it lacks become `?`.
- **Storage:** `<data dir>/reports/<id>.json` (the recording, so it can be rendered
  again), `<id>.pdf` and `<id>.info.json` (list entry). API: `GET /api/reports`,
  `GET /api/reports/{id}`, `GET /api/reports/{id}/pdf` (attachment), `DELETE`. Ids are
  checked to be alphanumeric.
- **UI:** a *Record test…* control in each server's header on Traffic Profile and
  Telemetry (name + note, then "Recording · name · m:ss" and *Stop and create report*,
  then a PDF link). A **Reports** page lists the key results (lost, outages, longest
  convergence, max latency, errors) with PDF download and delete.
- **Tests:**
  - Unit: loss-derived convergence of 2350 lost packets at 1000 pps = 2350 ms; short
    outages; small loss without an outage; counter resets; streams settled or still
    sending.
  - API: the simulated adapter can pull a cable (`simulate_link_down`: frames lost, Link
    Down/Up events), and record -> outage -> stop gives exactly that.
  - Live: the Docker memif link can't be unplugged (TRex accepts `link_up=False` there but
    traffic keeps flowing), so the live test checks a clean pg_id run gives no false loss.
  - E2E: record, run, stop, Reports page, PDF download.
- **Rejected:** browser-only export (the browser holds only 10 minutes and loses it when
  the tab closes; no archive); recording each traffic run automatically (setup actions
  between runs would be lost); a heavy charting stack (matplotlib) for the PDF.

## D-029 — Modern PDF report layout, one section per page (#32)
- **Date:** 2026-12-06 · **Status:** Accepted (user: a modern design, every section starts
  on a new page). Refines the PDF part of D-028.
- **Cover page:** a dark title band (kicker, test name, server, start, duration). Below it:
  - a **verdict banner**: "Clean run: no packet loss, no errors" or "Check: N packets
    lost, M outages, longest convergence …". A status colour (good/critical, reserved, D-020)
    on its left edge, always with the words, never colour alone;
  - **key-figure tiles**: lost packets, outages, longest convergence, max latency, errors.
    The tiles are neutral (accent top line); the number is large, its unit smaller;
  - *The test at a glance* (server, TRex version/mode/ports, recorded from-to, duration and
    samples, directions, user, counter resets), the **note**, and the **contents** with
    page numbers (ReportLab `TableOfContents`, `multiBuild`).
- **Sections:** each starts with a page break and a head with "SECTION 0n", the title and an
  accent rule: Test setup, Traffic, Loss and convergence, Streams (pg_id), ASTF flows, Port
  counters, Events, Method. Sections without content (no streams, no ASTF) are left out and
  the numbers close up.
- **Pages after the cover:** an accent strip, "TREX TEST REPORT" and the test name at the top;
  server, GUI version and page number at the bottom.
- **Tables:** a soft header band, zebra rows, no vertical rules; key/value lists without a
  header row. Header text in normal case (upper case broke narrow columns).
- **Charts:** unchanged (D-028).
- **Rejected:** the old continuous flow (sections split across pages); a coloured tile per
  value (status colours stay reserved for the verdict, with words).

## D-030 — Server list import/export as YAML or JSON (#35)
- **Date:** 2026-12-06 · **Status:** Accepted (user: importable/exportable in standards like
  YAML/JSON)
- **Export:** `GET /api/servers/export?format=yaml|json` (attachment
  `trex-gui-servers.yaml|json`). The document is
  `{format: trex-gui-servers, version: 1, servers: [...]}`. Each entry holds what the user
  set up: name, host, ports, user, timeout, daemon settings, port groups, port settings. It
  leaves out this GUI's id and timestamps, so the file can go to another GUI.
- **Import:** `POST /api/servers/import`, the file as the body. One parser for both,
  `yaml.safe_load` (JSON is YAML), at most 1 MiB. Also accepted: a bare list of entries.
  - Every entry is validated first with the same models as the API, including the daemon
    argument check (D-027) and the port group rules. If anything fails, **nothing changes**:
    422 `invalid_import` names the entry and the field, e.g.
    `entry 1 ('A'): daemon.extra_args: …`. Names twice in the file, another `format`, or a
    newer `version` are rejected too.
  - **Merge by name** (case-insensitive): an entry with a known name updates that server
    (its id stays, so the reports and the open pages still match); new names are added;
    **nothing is deleted**. Port groups and port settings change only if the file has them.
  - The result lists the added and updated names and is logged as an event.
- **UI:** *Export YAML*, *Export JSON* and *Import…* (file picker) next to *Add server* on
  the Server page; a line shows what was added and updated; errors are explained.
- **Dependency:** PyYAML (MIT), `safe_load` only (no object construction).
- **Rejected:** replacing the whole list on import (loses servers not in the file);
  importing ids (they would clash between GUIs); CSV (no nesting for daemon settings and
  port groups).

## D-031 — A recording starts the loaded traffic and stops it at the end (#33)
- **Date:** 2026-12-06 · **Status:** Accepted (user: start the stream when recording starts,
  if not already running; stop it when the recording ends). Extends D-028.
- `POST /api/servers/{id}/recording` takes `traffic` (default **true**). With it:
  - **Start:** ports this GUI owns that have a profile loaded but are not transmitting are
    started.
    - STL: each port with the multiplier it was last started with (or changed to) from this
      GUI, else the profile's own rate ("1"). The remembered rate belongs to the loaded
      profile: loading a profile, removing the streams or resetting the port forgets it
      (live e2e: a rate from an earlier profile was refused by one with a 500 pps minimum).
    - ASTF: the loaded profile with the last ASTF start options, continuous
      (`duration=-1`), when all ports are loaded.
    - Traffic that is already running is left alone. The actions go into the report
      ("Started traffic (recording)") and the event log; "no loaded traffic to start" is
      logged too.
  - **Stop:** before the final readings (D-028), this GUI's transmitting or paused ports are
    stopped ("Stopped traffic (recording ended)"). Then the two settle readings follow, so
    the report holds the full run including the drain. Also when the recording ends because
    the server disconnects (then without a stop).
- **UI:** the Record form has *Start loaded traffic now, stop it at the end*, on by default.
  Unticked, the recording only watches (the D-028 behaviour).
- **Rejected:** loading a profile at record time (which one is the user's choice, on the
  Traffic Profile page); stopping traffic another client started (ports this GUI owns
  only).

## D-032 — ASTF is the default mode (#34)
- **Date:** 2026-12-06 · **Status:** Accepted (user: ASTF mode should be default).
  Refines D-027.
- `DaemonSettings.mode` defaults to **ASTF**, and so does the server form. *Start ASTF* is
  the first and primary start button. The demo container seeds its entry with ASTF.
- The connect itself still detects the running mode (D-025): STL servers keep working.
- Existing entries keep their stored mode. The demo entry was switched to ASTF once.

## D-033 — ASTF: all ports or none, no single-port selection (#36)
- **Date:** 2026-12-06 · **Status:** Accepted (user: no option to mark single ports in ASTF
  mode; a note, and acquire all ports or none). Refines D-025.
- **Why:** TRex's ASTF client acquires the whole server context:
  `ASTFClient.acquire(force)` has no port list and the server's `acquire` RPC takes every
  port. Picking ports and pressing *Acquire* therefore always took all of them.
- **UI:** on an ASTF server the port table has no checkboxes. The buttons read *Acquire all*,
  *Force acquire all…* and *Release all*, and service mode acts on all ports too (it is
  server-wide on ASTF, D-026). A note says why. STL keeps the per-port selection.
- **Rejected:** limiting the traffic to chosen client ports with ASTF's `client_mask`
  (offered; the user chose all-or-none).

## D-034 — Telemetry counter tables: at most 3 in a row (#37)
- **Date:** 2026-12-06 · **Status:** Accepted (user: Packets below Packet rate and Bit rate
  L1/L2; at most 3 tables in a row, no scrolling). Refines D-022.
- Two rows: *Packet rate, Bit rate L1, Bit rate L2* on top; *Packets, Bytes, Error counters*
  below. Each row is a 3-column grid (2 below 1100 px, 1 below 720 px), and the tables fill
  their column, so nothing scrolls sideways.

## D-035 — Reports hold only the events of their time window (#38)
- **Date:** 2026-12-06 · **Status:** Accepted (user: only logs in the timeslot of the
  recording). Fixes D-028.
- **Cause:** TRex events were dated when the GUI fetched them, not when they happened. With
  no browser open the GUI fetches only while recording, so older events (e.g. "Port 0 was
  taken" from the acquire before the start) landed inside the recording.
- **Fix:**
  - recording start fetches the waiting TRex events first, so they go to the log, not
    the report;
  - TRex events keep their own time: the client stores the receive time as
    `YYYY-mm-dd HH:MM:SS` only, so an event fetched in a later second is dated to the end of
    its second (`event_time`), not to the fetch;
  - the PDF lists only events between start and stop (`events_in_window`).

## D-036 — Time reference: NTP measured, PTP via the host's linuxptp (#39)
- **Date:** 2026-12-06 · **Status:** Accepted (user: an NTP/PTP server option for reference
  with other logs; "NTP query + PTP via host").
- **Why:** every time in logs and reports comes from the GUI server's clock. To match them
  with switch and DUT logs, the GUI states how far that clock is from a reference.
- **Setting:** one for the whole GUI (all times come from its clock), on the Server page:
  *None*, *NTP server* (host, host:port or [IPv6]:port), or *PTP* (ptp4l socket, domain).
  Stored in `<data dir>/timeref.json`. API: `GET/PUT /api/timeref`,
  `POST /api/timeref/check`.
- **NTP:** an SNTP query (RFC 4330, stdlib UDP), best of 4 by round trip. Gives the offset
  (reference − GUI clock), uncertainty (half the round trip), stratum and reference id.
  Unsynchronized servers (stratum 0, LI=3) count as failed.
- **PTP:** the host's clock follows PTP with linuxptp (ptp4l, plus phc2sys for hardware
  timestamping). The GUI sends GET TIME_STATUS_NP and PORT_DATA_SET management messages to
  ptp4l's Unix socket, the same messages linuxptp's `pmc -z` sends. It reads the offset to
  the master, the grandmaster and the port state.
  - **Default socket:** ptp4l's read-only `/var/run/ptp4lro` (mode 0666), so the GUI needs no
    root.
  - **When it counts as working:** SLAVE with a grandmaster, or this host being the
    grandmaster itself (MASTER, no other grandmaster).
  - **No correction:** the system clock is PTP time, so nothing is added; the offset to the
    master is shown as the sync quality.
- **When it is measured:** every 60 s, also with no browser, when the setting changes, and
  at every recording's start and end. Recordings keep every measurement.
- **Shown:**
  - **Server page:** the status, e.g. "NTP ntp.lab (stratum 2, ref 10.0.0.1) · GUI clock
    offset +12.5 ms ±0.4 ms", or why it fails.
  - **Logs page:** times are reference times, and the column says *Time (NTP)*.
  - **Reports:** a *Time reference* line on the cover (the median offset, worst
    uncertainty, drift, measurements), all absolute times in reference time, an
    events *Clock* column with milliseconds, and the method.
- **Tests:**
  - a fake NTP server 5 s ahead;
  - PTP messages built and parsed, and a fake ptp4l socket;
  - a CI job with real linuxptp (master and slave on a veth pair, software timestamping),
    queried as a normal user. Checked against linuxptp 4.0: the same values as
    `pmc GET TIME_STATUS_NP`;
  - an e2e test with a fake NTP responder 2 s ahead.
- **Rejected:**
  - correcting every stored timestamp (it would mix corrected and uncorrected times; the
    offset is applied when times are shown);
  - running a PTP slave inside the GUI (needs hardware timestamping and root);
  - parsing `pmc` output (CLI scraping);
  - a time reference per TRex server (the times come from the GUI server's clock).

## D-037 — Documentation in ASD-STE100 Simplified Technical English
- **Date:** 2026-12-07 · **Status:** Accepted (user: rewrite the documentation with the
  ASD-STE100 standard).
- **Scope:** `README.md`, `backend/README.md`, `docker/trex-server/README.md` and
  `docker/demo/profiles/README.md`, and all new user documentation.
  - Not in scope: `DECISIONS.md`, `PREFERENCES.md` and `CLAUDE.md`. These are the project's
    decision log and agent memory, not user documentation. Their old entries stay as written.
  - Not in scope: the UI texts and code comments.
- **Rules applied:**
  - procedures at most 20 words a sentence, descriptions at most 25;
  - one instruction a sentence, in the imperative, as numbered steps;
  - active voice, simple tenses, no contractions, no phrasal verbs;
  - STE approved words ("necessary" for "need", "show" for "display"); technical names
    and UI labels unchanged;
  - WARNING blocks for the risks (no login, the daemon port without authentication) and
    NOTE blocks for important information.
- **Also fixed:** the README listed four pages (there are five: *Reports* was missing) and
  said CI runs on three OSes (Linux only since D-024).
- **Effect on CI:** the Linux install steps are now headed "**Step N.**"; the extractor
  `scripts/readme_linux_steps.py` looks for "**Step 6." (it ran the same commands before and
  after).
- **Rejected:** rewriting the decision log (it would change the record of past decisions).

## D-038 — TRex platform config made, kept and pushed by the GUI (#41, fixes #40)
- **Date:** 2026-12-08 · **Status:** Accepted (user: the GUI must connect also when no
  trex_cfg.yaml exists; guide the user to create one, use it, change it later, save/import/
  export it; explain every setting)
- **Mechanism:** only RPCs of the release's `trex_daemon_server` (D-027, D-001), no SSH:
  - `get_devices_info` (via `CTRexClient.server`, the client has no wrapper): the host's NICs
    with driver, MAC, NUMA and the *Active* flag (management connection);
  - `get_trex_config` / `get_file`: the host's file (default `/etc/trex_cfg.yaml`);
  - `push_files`: the GUI config goes to the daemon's files folder as
    `/tmp/trex_files/trex_gui_cfg.yaml` **before each start**, then `start_stateless(cfg=…)`
    (`--cfg`). /tmp may be cleared at reboot; pushing every time makes that harmless.
- **Storage:** `daemon.trex_config` in the server entry. So the server list export/import
  (D-030) carries it, it is validated with the same models, and every GUI user sees it. It
  wins over `daemon.cfg` (a path on the host).
- **Model** (`adapter/trex_config.py`): the keys the editor sets (interfaces, port_info,
  c, low_end, platform, prefix, limit_memory, port_bandwidth_gb, zmq ports) are typed and
  checked: version 2; ≥2 and an even number of interfaces (pad with `dummy`); interface
  strings `[A-Za-z0-9_=.,:/@+-]` (they reach DPDK); unique interfaces; one port_info per
  port; IPv4 + gateway together; MAC format; `enable_zmq_pub` not false (the daemon needs
  it); platform threads unique and enough for `c`. **All other keys are kept** (pydantic
  `extra="allow"`), so a hand-written file survives import → edit → export. The entry's
  RPC/async ports must equal the config's zmq ports (the editor writes them).
- **State:** `DaemonStatus.config` = `gui` | `host` | `missing` | null. A start that fails
  with the daemon's *Platform config file … does not exist* becomes
  `trex_config_missing` (409); the UI opens the guided setup instead of an error.
- **#40:** a JSON-RPC fault (`ProtocolError((code:int, message))`) is a **reply** of the
  daemon → `daemon_error` with the reason after `| Exception:`. Only transport errors
  (refused, timeout, HTTP-level, DNS) are `daemon_unreachable`. Before, the name
  "ProtocolError" alone made every fault "not reachable".
- **UI:** a step editor (Source → Interfaces → Addresses → CPU → More → Review) in a dialog.
  Guided draft: every NIC not *Active*; DPDK for known PMD drivers, else the Linux interface
  via `--vdev=net_af_packetN,iface=…`; an odd count gets a dummy; loopback addresses per
  pair (a port paired with a dummy keeps TRex's defaults). Live checks (odd count,
  duplicates, management NIC, unknown driver, NUMA mismatch in a pair). The review shows
  the bridge-made YAML and its warnings; *Edit YAML* round-trips through the bridge's
  parser; *Export file* downloads it; *Save and start* saves, then starts. Every field has
  an explanation (`HELP` in `lib/trexConfig.ts`).
- **Verified live** against the real v3.08 daemon (second daemon on another port, own veth
  pair, own ZMQ ports/prefix/cores): detection host/missing/gui, `trex_config_missing`,
  NIC list, push + `--cfg` start in 3 s, ASTF traffic 556/556 connections.
- **Known limit:** after a GUI start the daemon remembers the pushed path for
  `get_trex_config`, so an entry without a GUI config on such a host may show *host* until
  the daemon restarts; the start then still maps a missing file to `trex_config_missing`.
- **Rejected:** writing `/etc/trex_cfg.yaml` on the host (no daemon RPC can, and it would
  change the host for other users); SSH (D-027); showing the daemon's
  `get_trex_config_metadata` texts (short developer notes for 15 keys; the GUI has its own
  explanations for each field it shows); a separate config library (configs live with their server and travel with
  the server list; files cover reuse).

## D-039 — LLDP/CDP on Linux interface (af_packet) ports: promiscuous mode via the TRex API (#42)
- **Date:** 2026-12-11 · **Status:** Accepted (user: on fresh hosts, LLDP/CDP must work and be
  managed centrally by the GUI host, not only documented)
- **Problem:** with `--vdev=net_af_packetN,iface=…`, TRex gets only the frames that the kernel
  accepts. The NIC's multicast filter drops `01:80:c2:00:00:0e` (LLDP) and
  `01:00:0c:cc:cc:cc` (CDP), so no neighbor shows. Seen on a QLogic QLE8362 (qlcnic):
  `allmulti 0`, no neighbors; `tcpdump` hides the problem (it sets promiscuous mode itself).
- **Mechanism:** while discovery runs on an acquired port with the driver `net_af_packet`,
  the adapter sets the TRex port attribute `promiscuous` (`set_port_attr`, a client API,
  D-001). The af_packet PMD then sets `IFF_PROMISC` on the Linux interface. The adapter
  clears it when discovery stops on the port, on release and on disconnect — only when the
  adapter set it (a mode that someone else set stays). The check runs once per discovery
  capture, so a reset (which removes the capture) or a TRex restart (new connection) heals.
- **Verified live** (TRex v3.08, QLE8362, `allmulti 0`): attribute on → interface `PROMISC`,
  6 LLDP/CDP frames in 70 s; attribute off → 0 frames.
- **Scope:** only af_packet ports. DPDK ports keep their mode: promiscuous mode there would
  also count foreign unicast frames in the port counters, and was not needed so far.
- **Fixed with it:** the ASTF `release` did not stop discovery first (capture, service mode).
- **Rejected:** the TRex `multicast` attribute (the af_packet PMD has no all-multicast
  operation, as far as known); a host service or udev rule (needs root on each host, outside
  the GUI); a new daemon RPC (a patch of TRex); SSH (D-027).

## D-040 — Documentation in the GitHub Wiki, source in `docs/wiki` (STE per D-037 applies)
- **Date:** 2026-12-11 · **Status:** Accepted (user: move the documentation into the GitHub
  Wiki; separate what was done for development/testing from what is needed to download and
  install TRex and the GUI server)
- **Structure:** two tracks, shown on *Home* and in `_Sidebar.md`.
  - *Install and operate:* Install TRex (host, packages, release download, daemon service,
    firewall, test ports, transceivers, config), Install the GUI server (steps 1–6, HTTPS,
    settings table, update, uninstall), First steps, User guide, Troubleshooting (from the
    TRex-01 lab: missing config, daemon unreachable, SFP without link, traffic not through
    the switch, no LLDP/CDP, low rate).
  - *Develop and test:* Development (architecture, backend, client, frontend, rules,
    documentation), Testing (unit, Docker test server, integration, e2e, real-host tests,
    CI jobs), TRex-Demo.
  - The README keeps the introduction and links to the wiki. `backend/README.md` and
    `docker/trex-server/README.md` point to the wiki.
- **Mechanism:** the pages are Markdown files in `docs/wiki` (file name = page name).
  `.github/workflows/wiki.yml` copies them to `<repo>.wiki.git` on each push to `main` that
  changes `docs/wiki` (and on manual dispatch), with `GITHUB_TOKEN` (`contents: write`).
  The wiki is a copy: edits in the wiki web UI are overwritten.
- **Why the source stays in the repository:** the CI job *linux-install* runs the documented
  install commands (#13); a wiki-only page would not be tested and could drift. Doc changes
  go with the code change in one commit. `scripts/readme_linux_steps.py` became
  `scripts/install_steps.py` and reads `docs/wiki/Install-GUI-Server.md`, section
  *Installation steps*.
- **Also fixed:** the install note "the repository is private" (it is public); the in-app
  hints that pointed to the README (daemon unreachable, server form, CLI port hint) point to
  the wiki pages.
- **Known limit:** GitHub creates the wiki repository only when the first page is saved in
  the web UI; until then the workflow fails with that instruction.
- **Rejected:** editing the wiki directly (no CI check of the install steps, no review with
  the code); a docs site (GitHub Pages, MkDocs): more machinery, the user asked for the wiki.

## D-041 — Counters cleared at each start (#43); Telemetry opens after start, as an option (#44)
- **Date:** 2026-12-11 · **Status:** Accepted (user: #43 always on, #44 an option)
- **#43, bridge:** `/traffic/start` and `/astf/start` clear the counters before they start
  (`clear_before_start`), with no request field (always). STL: only the ports of the start
  request (the group), so a parallel group keeps its counters. pg_id flow/latency statistics
  are server-wide in TRex (`clear_flow_stats`/`clear_latency_stats`): cleared only when no
  other port transmits or is paused. ASTF: all ports and the client/server traffic counters
  (`clear_traffic=True`). The Logs page gets *Counters cleared before the start (…)*.
  - **Not during a recording:** the report takes pg_id and ASTF results as last minus first
    sample; a reset mid-recording would make them wrong. The bridge logs *Counters not
    cleared at start: a recording is running*. The recording's own auto-start (#33) never
    clears.
  - TRex's `clear_stats` sets a baseline in the client object: the GUI's own session (stats,
    recording) sees zero; other clients (console, scripts) keep their own view.
- **#44, UI:** after a successful Start (STL group card or ASTF card), the UI goes to
  `#/telemetry?server=<id>&group=<name>` (ASTF: no group) and makes the server visible
  (primary in single view, added in multi view), then scrolls to it. With `group`, the
  Telemetry page shows only that group's ports in the charts, the scope list and the per-port
  counters, with a bar *Group … · ports …* and *Show all ports*. Server totals and pg_id
  statistics stay server-wide. No switch after a failed Start, Update, Pause or Resume.
  - Option *Open Telemetry after start* on every traffic card, one value per browser
    (localStorage `trex-gui.open-telemetry-after-start`, default on), shared live by all cards.
  - The router reads parameters after `?` (`parseParams`, `hrefFor(id, params)`); the page id
    ignores them, so old bookmarks work.
- **Rejected:** a "clear counters" checkbox (user: always); clearing during recordings
  (breaks the report); forcing the switch to Telemetry (user: an option); a separate
  Telemetry page per group (the filter on the existing page is enough).

## D-042 — The traffic form stays until the profile is unloaded (#48)
- **Date:** 2026-12-15 · **Status:** Accepted (user: "persistent until unloaded, with all
  variables and multipliers")
- **What:** the form of each STL port group (path, tunables, multiplier, duration, force) and
  of each ASTF server (path, tunables, multiplier, duration, latency, no close, IPv6) is kept in
  localStorage under `trex-gui.traffic.<server id>.stl.<group>` / `.astf`
  (`lib/trafficForm.ts`). A page change (#44 opens Telemetry after Start) or a reload restores
  it. The last successful load is stored too and shown as *Loaded: <path> · tunables …*.
- **Unload = reset:** a successful **Remove all streams** (STL) / **Clear profile** (ASTF)
  removes the stored form and shows the defaults. Stop does not unload.
- **Not on TRex any more:** if all ports of the group are idle (e.g. TRex restarted), the note
  says *not on TRex now* and the values stay for a new load; the GUI does not reload by itself.
- **Per browser, not in the bridge:** like the other UI options (#44). The bridge keeps no
  per-user form state. Stored fields are checked field by field; a missing or wrongly typed
  field takes its default.

## D-043 — Host network from DHCP: a helper on the host, read through the daemon (#49, #50)
- **Date:** 2026-12-15 · **Status:** Accepted (user: "host helper" and "verdict + Use button")
- **Problem:** the TRex daemon cannot tell the host's IP addresses or DHCP leases
  (`get_file` reads only the TRex package and `/tmp/trex_files`; `get_devices_info` gives
  NICs and drivers only). The GUI may not run commands on the host (D-001).
- **Helper:** `deploy/linux/trex-host-netinfo` (Python 3 stdlib, systemd timer every 30 s, as
  root, read-only on the host) writes JSON version 1 to `/tmp/trex_files/host_netinfo.json`
  (read by the bridge with the daemon's `get_file`, also for a remote host) and to
  `/run/trex-host-netinfo.json` (read by the bridge as a file for the GUI host's own NTP).
  Sources: `ip -j addr/route` (the kernel's `dynamic` flag = DHCP), DHCP options from
  `nmcli`, systemd-networkd leases or dhclient lease files. Subprocess calls are in the
  helper, not in `src` (the API-only guard is unchanged).
- **Verdict per TRex port** (`hostnet.port_verdicts`): the interface with the port's MAC.
  af_packet + IPv4 = usable (Linux keeps the lease; TRex shares the interface); DPDK = not
  usable (Linux loses the interface, the lease is not renewed); no IPv4 = not usable.
  Warnings: ARP flux (another interface in the same subnet and arp_ignore < 1), no gateway,
  static address, data older than 5 min.
- **Use:** `POST /ports/ipv4` → `set_l3_mode(port, src, dst)`; TRex allows it only in service
  mode, so the adapter switches service mode on for the call and back. Destination = the DHCP
  gateway by default, editable. The profile's stream addresses are not changed.
- **NTP from DHCP:** `GET /api/timeref/dhcp-ntp` lists option-42 servers of the GUI host and
  of every TRex host with a daemon; the Time reference card offers them as choices. The lab's
  DHCP server (2026-12-15) sends no option 42: the card says *none*.
- The simulated ports report the driver `net_af_packet` (they behave like Linux-interface
  ports); FakeDaemon gives helper data (host name containing `nohostnet`: none).

## D-044 — A config saved while TRex runs: notice and an asked restart, never automatic (#51)
- **Date:** 2026-12-15 · **Status:** Accepted (user: "implement both")
- **Problem:** TRex reads `trex_cfg.yaml` only at start. **Save** while TRex runs changed
  nothing, and the Server page showed *Config: GUI* as if the change were active.
- **No automatic restart:** a restart stops all traffic and ends every session on TRex
  (also other users'), so it is always the user's choice.
- **Detection:** `DaemonStatus.running_config` (gui/host) from the `--cfg` of the TRex command
  line; for the GUI's pushed file (`/tmp/trex_files/trex_gui_cfg.yaml`) the daemon reads it
  back (`get_file`) into `running_trex_config`. The bridge computes `ServerState.config_pending`
  from the saved config and the cached status, so a save shows the notice at once, without a
  daemon call. Pending: GUI file differs from the saved config, or the GUI config was removed,
  or TRex runs with a host file while the GUI has a config. File not readable = not pending
  (no notice for nothing). Works after a GUI restart and for TRex started elsewhere.
- **Restart:** `POST /api/servers/{id}/daemon/restart` = stop (as Stop TRex: disconnect,
  finish a recording) + start (mode: given, else the running mode, else the entry's), then
  connect. UI: **Restart TRex** on the server row while pending, and **Save and restart** in
  the editor while TRex runs; both ask first (*Later* keeps the notice).
- **Not covered:** changes of the server entry's start options (cores, software, extra
  arguments) also need a restart; the notice is about the TRex config only.
