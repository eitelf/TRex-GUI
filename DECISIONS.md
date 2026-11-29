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

## D-003 — Universal OS support (Linux, macOS, Windows)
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
- **Current blocker:** GitHub CLI (`gh`) not installed on the dev machine and the repo is
  private, so Issues cannot be read yet. Until `gh` is authenticated, proposed issues are kept
  in `ISSUES_BACKLOG.md` and nothing is pushed without user approval.

## D-005 — Licensing: keep MIT, do not vendor trex-core
- **Date:** 2026-11-29 · **Status:** Proposed
- **Decision:** Keep the repo's MIT license. Do **not** vendor or redistribute trex-core
  client code; users point the GUI at their own TRex client package (shipped with every TRex
  release, `trex_client_v*.tar.gz` / `scripts/automation/trex_control_plane/interactive`).
  This avoids mixing trex-core's license terms into this repo.
- **To revisit:** if we want a one-click bundle that includes the client, add the required
  upstream license/NOTICE files first.

## D-006 — Proposed MVP stack: Python bridge + TypeScript web UI
- **Date:** 2026-11-29 · **Status:** Proposed (awaiting user confirmation)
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
- **Date:** 2026-11-29 · **Status:** Proposed
- **Decision:** The bridge listens on `127.0.0.1` only by default; binding to other
  interfaces needs an explicit flag plus a token, because it can start real traffic on
  production lab equipment.
