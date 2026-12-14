## Jira

DSYNC-

## What and why

<!-- One or two sentences. Link the ticket; the ticket holds the detail. -->

## Full local check

<!-- Paste the pytest summary line and `check-full: PASSED` from `make check-full` (or `python scripts/dev.py check-full`). The land gate needs it: CI runs only the fast gate on a PR (docs/developer/local-checks.md). -->

## Type

- [ ] Feature / district or SIS integration
- [ ] Bug fix
- [ ] Docs / process
- [ ] Dependency bump or chore

## Checklist

- [ ] Branch, PR title and commits carry the Jira key (e.g. `DSYNC-123`)
- [ ] `make check-full` is green locally and quoted above; the PR's CI gate is green
- [ ] `CHANGELOG.md` updated if user-visible
- [ ] If output CSVs changed: `docs/developer/output-contract.md` updated
- [ ] If this ships in a release: ticket has the matching fix version
