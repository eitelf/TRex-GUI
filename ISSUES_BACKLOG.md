# Issues backlog (local staging)

GitHub Issues could not be read (the repo is private and the `gh` CLI isn't installed). These
are **draft** issues for the MVP. Once `gh` is authenticated, create them on GitHub, then
replace each `DRAFT-n` with its real `#number`. GitHub is the source of truth after that.

| Draft | Title | Acceptance criteria (summary) |
|---|---|---|
| DRAFT-1 | Repo scaffolding + CI matrix (Linux/macOS/Windows) | `pytest` + frontend tests + lint run green on all 3 OSes in GitHub Actions |
| DRAFT-2 | `TrexAdapter` interface + `FakeTrexAdapter` | Typed DTOs; fake supports connect/acquire/start/stop/stats; 100% of adapter interface covered by tests |
| DRAFT-3 | Real adapter over `STLClient`/`ASTFClient` | Uses only `@client_api` methods; guard test fails on `*_line` or `subprocess`; timeouts and `TRexError` mapped to typed errors |
| DRAFT-4 | Bridge REST + WebSocket API (FastAPI) | OpenAPI schema published; session worker thread serialises commands; stats pushed at a configurable rate |
| DRAFT-5 | UI: connection manager | Host/ports/user/mode (STL/ASTF); shows server version and system info; clear error on refused/timeout/API-version mismatch |
| DRAFT-6 | UI: ports view | List ports with state/link/speed; acquire/release (incl. force); service mode toggle |
| DRAFT-7 | UI: STL traffic control | Load a profile file and tunables, then start/stop/pause/resume/update the multiplier per port |
| DRAFT-8 | UI: ASTF traffic control | Load profile, start/stop/update the multiplier, profile states |
| DRAFT-9 | UI: live telemetry dashboard | Global and per-port TX/RX pps and bps, errors; latency stats; charts update without a page reload |
| DRAFT-10 | Event and error log panel | Async events plus API errors shown with timestamps, filterable |
| DRAFT-11 | Integration test against a real TRex server | Linux CI job (or documented manual run) passes connect → acquire → start → stats → stop |
| DRAFT-12 | Cross-platform install and run docs | README steps verified on Windows, macOS and Linux |
