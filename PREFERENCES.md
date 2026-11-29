# User Preferences

Preferences stated by the project owner. **Read this file before starting any task and follow
it strictly.** Update it immediately whenever a new preference is stated; if a new instruction
conflicts with an entry, ask or record the superseding preference (with date) instead of
silently drifting.

## Workflow rules (stated 2026-11-29)
- Work like a senior systems / full-stack engineer.
- Read the repository and the relevant TRex APIs before writing code or making assumptions.
- API-first / API-only control of TRex (see DECISIONS.md D-001, D-002).
- Must run on Linux, macOS and Windows (D-003).
- GitHub Issues-driven: check Issues first, reference them (`Refs #n` / `Fixes #n`), verify
  acceptance criteria, never push unverified or broken builds (D-004).
- Record every decision in `DECISIONS.md` and every preference here, and commit them with the
  work they belong to.
- Ask before pushing when GitHub tooling isn't configured.

## Commit style
- Git identity: Frank Eitel. Commits end with the Claude co-author trailer.
- _Open:_ Conventional Commits (`feat:`, `fix:`, `docs:` …)? — awaiting confirmation.

## UI
- _Open:_ theme (dark / light / follow OS), density (compact vs. comfortable) — awaiting
  confirmation.

## Testing depth
- _Open:_ awaiting confirmation (proposed: unit + contract tests on every PR across all 3 OSes;
  integration tests against a real TRex server in a Linux job).
