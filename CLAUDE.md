# TRex-GUI — agent instructions

**Before any task, read `PREFERENCES.md` and `DECISIONS.md` and follow them strictly.**

- When the user states a preference → update `PREFERENCES.md` immediately.
- When a decision is made → add an entry to `DECISIONS.md` (date, rationale, rejected
  alternatives). Superseding entries must reference the old ID.
- Commit memory-file changes together with the work they belong to.
- Check GitHub Issues before implementing (`gh issue list`, `gh issue view <n>`); reference
  them in commits. If `gh` is unavailable, use `ISSUES_BACKLOG.md` and ask before pushing.
- Documentation: edit `docs/wiki/*.md` (published to the GitHub Wiki by `wiki.yml`, D-040),
  not the README and not the wiki web UI. Keep user pages (*Install and operate*) and
  developer pages (*Develop and test*) separate.
- TRex is controlled only via `@client_api` methods of the official client; never `*_line`
  console methods, never CLI scraping (D-001).
