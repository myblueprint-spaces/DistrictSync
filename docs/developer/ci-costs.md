# CI costs

The repo goes private within months. From then on, GitHub-hosted Actions minutes count against the org's paid quota, and artifact and cache storage counts too. Owner direction (2026-12-14): be conservative. The developer runs the full suite and checks **locally** ([`local-checks.md`](local-checks.md)); CI runs only what is necessary.

## Private-repo multipliers

| Runner | Minute multiplier |
|---|---|
| Linux (`ubuntu-*`) | 1x |
| Windows (`windows-*`) | 2x |
| macOS (`macos-*`) | 10x |

Each job is billed in whole minutes, rounded up, so a 20-second job costs a full minute. A standard private-repo Linux runner has 2 cores, against 4 on a public repo, so `-n auto` gains less once the repo is private.

## Usage measured 2026-12-14 (before DSYNC-133)

- 93 workflow runs in 30 days. CI was about 262 wall-minutes; flet-verify about 64.
- Artifact storage peaked around 1.6 GB, and caches held 367 MB.
- A pull request's CI run averaged **25.0 job-minutes** (26.9 billable) and **16.7 wall-minutes**, measured over the last 15 green PR runs. Most of that is the full suite (about 11 to 12 minutes) plus the ubuntu drift matrix (about 2.5 minutes) on every PR push.
- flet-verify on a PR averaged 2.7 job-minutes (Linux only, and only when its paths change).

## What runs where (DSYNC-133)

| Event | `ci.yml` | `flet-verify.yml` | `release.yml` |
|---|---|---|---|
| Pull request | `test` = fast gate: no-email, ruff, mypy, bandit, config validation, `python scripts/dev.py select pr` (contract, config and golden-snapshot tests, plus the tests mapped from the changed files; the whole suite when a change can reach any test). Drift matrix (ubuntu) only if its paths changed. | Linux pack only if its paths changed | — |
| Push to `main` | Full suite + 80% coverage (`-n auto`), `dependency-audit`; `test-windows` and drift (ubuntu) only if their paths changed | — | — |
| `v*` tag | Everything: full suite, `test-windows`, drift on ubuntu + windows | — | `ci-green` waits for the tag's own CI run; Linux + macOS packs; MSI |
| Dispatch | Everything | Windows + Linux (no macOS) | Rehearsal: MSI + Linux pack, no macOS; release-shape: + macOS |

"Paths that need them" is [`scripts/ci_changes.py`](../../scripts/ci_changes.py): the Windows leg follows the scheduler, utils, SFTP, update, `main.py`, `app_config.py`, the ETL loader, the CI setup, and any changed test file that carries a Windows-only test; and the drift matrix follows `src/etl/`, `src/config/`, `config/mappings/` and the matrix fixtures. A base it cannot diff against runs every leg.

The land gate is the PR gate green on CI **plus** the full local suite green and quoted (`make check-full`). The full suite on `main` is the backstop: a red `main` run is a stop-the-line event, and it still gates a release because the tag's own CI run must be green.

## Guardrails (pinned by `tests/test_ci_workflow_shape.py`)

- Every `actions/upload-artifact` has an explicit `retention-days` of 7 or fewer (the default is 90). Today they are all 1.
- Every workflow triggered by `pull_request` has `concurrency` with `cancel-in-progress` on pull requests, so a new push cancels the superseded run.
- No workflow uses `pull_request_target`.
- macOS runs only in `release.yml` on a tag or a release-shape dispatch (`flet-pack.yml`'s `macos` input defaults to off); Windows pytest never runs on a pull request.
- `setup-python` caches pip downloads (`cache: pip`). Cache storage does not bill minutes, but it counts toward the 10 GB cache limit; old entries are evicted.

## Checking usage

```
gh run list --limit 100 --json workflowName,event,createdAt,updatedAt
gh api repos/myblueprint-spaces/DistrictSync/actions/cache/usage
gh api repos/myblueprint-spaces/DistrictSync/actions/artifacts --jq '[.artifacts[].size_in_bytes] | add'
```

The org's billing page shows minutes by runner OS once the repo is private.
