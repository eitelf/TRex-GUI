# User Preferences

Preferences stated by the project owner. **Read this file before starting any task and follow
it strictly.** Update it immediately whenever a new preference is stated; if a new instruction
conflicts with an entry, ask or record the superseding preference (with date) instead of
silently drifting.

## Workflow rules (stated 2026-11-29)
- Work like a senior systems / full-stack engineer.
- Read the repository and the relevant TRex APIs before writing code or making assumptions.
- API-first / API-only control of TRex (see DECISIONS.md D-001, D-002).
- **Web application, Linux server** (2026-12-01, supersedes "Linux, macOS and Windows"):
  the UI works in any browser; the GUI server runs on Linux only. No multi-OS work (D-024).
- GitHub Issues-driven: check Issues first, reference them (`Refs #n` / `Fixes #n`), verify
  acceptance criteria, never push unverified or broken builds (D-004).
- Record every decision in `DECISIONS.md` and every preference here, and commit them with the
  work they belong to.
- Ask before pushing when GitHub tooling isn't configured.

## Commit & push style (confirmed 2026-11-29)
- Git identity: Frank Eitel. Commits end with the Claude co-author trailer.
- **Conventional Commits** (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:` …), with
  `Refs #n` / `Fixes #n` footers.
- **Push whenever the work is successful, working code**: tests and checks pass first. No
  separate approval needed per push.

## Documentation (stated 2026-12-07)
- **Write the documentation in ASD-STE100 Simplified Technical English** (D-037): README files
  and other user documentation. Short sentences, approved words, one instruction per
  sentence, imperative steps, WARNING/NOTE for safety and important information.
- **The documentation lives in the GitHub Wiki** (stated 2026-12-11, D-040), in two separate
  tracks: *Install and operate* (download and install TRex and the GUI server, first steps,
  user guide, troubleshooting) and *Develop and test* (development, tests, CI, demo). The
  README only introduces the project and links to the wiki.

## Scope & stack (confirmed 2026-11-29)
- Python bridge + React web UI (D-006). STL first, ASTF later (D-008).
- Target the **latest TRex release** (v3.08 as of 2026-11-29). There's no lab server, so use
  **Docker** for the test server (D-009).
- MIT license, user supplies the TRex client "for now" (D-005).

## Deployment (stated 2026-11-29)
- GUI reachable on **port 80**; **HTTPS on 443 optional**, with a custom certificate or a
  default self-signed one; port 80 redirects to HTTPS when it's on (D-015).
- **No login**: trusted lab network.
- Linux install as a **systemd service** (documented in the wiki: *Install the GUI server*).

## UI
- **Theme follows the OS setting by default** (`prefers-color-scheme`), with a manual
  light/dark override (confirmed 2026-11-29).
- _Open:_ density (compact vs. comfortable). Default to comfortable until stated.
- Page names: **Server, Traffic Profile, Telemetry, Logs** ("Traffic" renamed to "Traffic
  Profile" on 2026-11-29, #19; the URL stays `#/traffic`).

- **Port groups** (#21, #23): TRex pairs are the default; groups are defined **per server**;
  a group may hold several pairs, **paired by order**; never a group without source or
  destination, never uneven counts (stated 2026-11-29 / 2026-12-01).
- Per-port counters: **small tables, TX and RX side by side**, not one wide table (#22,
  2026-12-01). **At most 3 tables in a row**, rates on top and counts below, no scrolling
  (#37, 2026-12-06).
- **ASTF: no single-port selection**; a note, and all ports or none (#36, 2026-12-06).
- **Reports list only what happened during the recording** (#38, 2026-12-06).
- **Time reference** (#39, 2026-12-06): an NTP server (measured) or PTP (host clock via
  linuxptp), so logs and reports can be matched with other devices' logs.
- **LLDP/CDP discovery is a per-port switch**, off by default (#26, 2026-12-01). Ports can be
  named; group and role are separate columns (#25).
- **ASTF** (#8, 2026-12-01): supported next to STL; the bridge picks the mode on connect.
- **Test reports** (#31, 2026-12-02): a *Record test* button per server; the GUI server
  records and renders PDF reports kept on a Reports page. Focus: errors, latency,
  lost packets and convergence time (e.g. pulling a cable while traffic runs).
- **TRex start/stop from the GUI via TRex's daemon** (#30, 2026-12-02): the mode (STL or
  ASTF) is chosen in the GUI. TRex-Demo is one TRex switched from the GUI (no second
  ASTF container).
- **ASTF is the default mode** (#34, 2026-12-06) for starting TRex and in the server form.
- **Recording drives the traffic** (#33, 2026-12-06): starting a recording starts loaded
  traffic that is not running; ending it stops the traffic (a checkbox, on by default).
- **PDF reports look modern** (#32, 2026-12-06): a cover with the verdict and key figures;
  **every section starts on a new page**.
- **Server list import/export** in standard formats, **YAML and JSON** (#35, 2026-12-06);
  import merges by name and never deletes.
- **TRex-Demo runs 4 ports** so groups and parallel profiles can be tried (2026-12-01).
- **TRex platform config in the GUI** (#41, 2026-12-08): the GUI must connect also when the
  host has no trex_cfg.yaml. If none exists, guide the user to create one; once created, use
  it; it can be changed at any time; save, import and export it; **every setting is
  explained/guided**.
- **Counters start at zero with each start** (#43, 2026-12-11): always, without an option
  (except during a recording, which needs its own baseline).
- **Open Telemetry after start** (#44, 2026-12-11): the switch to the Telemetry page of the
  started traffic is an option (on by default), not forced.
- **Fresh hosts need no manual setup; the GUI host manages it** (#42, 2026-12-11): when a
  feature needs a host setting (e.g. promiscuous mode for LLDP/CDP on af_packet ports), the
  GUI sets it via the TRex API where possible — documentation alone is not enough.
- **Host data the daemon cannot give comes from a small read-only helper on the host**
  (#49/#50, 2026-12-15): read through the daemon, never by SSH or commands from the GUI.
  The GUI tells per port if the host's DHCP address is usable and can apply it (D-043).
- **Never restart TRex without asking** (#51, 2026-12-15): show that a saved config waits
  for a restart and offer the restart with a confirmation (D-044).
- **Traffic forms stay until the profile is unloaded** (#48, 2026-12-15): profile, tunables,
  multiplier and options survive page changes and reloads; only Remove all streams / Clear
  profile resets them (D-042).

## Testing depth
- Unit + contract tests on every push on Linux (multi-OS CI dropped 2026-12-01, D-024);
  integration tests against TRex in Docker in a Linux CI job.
