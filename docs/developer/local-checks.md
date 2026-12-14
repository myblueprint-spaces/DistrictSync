# Local checks: how to make a change

DistrictSync's full test suite and code checks run **on your machine**, not on GitHub. A pull request on GitHub runs only a fast gate (a few minutes); the full suite runs again on `main` after the merge as a backstop. Why: Actions minutes cost money once the repo is private (see [`ci-costs.md`](ci-costs.md)).

This page is written for anyone, including a person new to the project or an AI agent. Follow it in order.

## One-time setup

From the repository folder:

```
make setup
```

No `make` (a stock Windows machine)? Run the same thing directly:

```
python scripts/dev.py setup
```

It installs the development tools (`requirements-dev.txt`) and runs `git config core.hooksPath .githooks`, so git uses the hooks that are checked into the repo. Run it again in a fresh clone. A worktree shares its clone's setting, and the relative path means each worktree uses its own copy of the hooks.

## The path for every change

1. **Ticket.** Create a Jira ticket in project DSYNC first ([`jira-automation.md`](jira-automation.md)). Never move its status by hand.
2. **Branch.** `git switch -c DSYNC-123-short-summary main`
3. **Change, then quick check.** `make check` (or `python scripts/dev.py check`) runs ruff and only the tests your changed files map to. Seconds to a couple of minutes. Repeat as you work.
4. **Commit.** `git commit -m "DSYNC-123 type(scope): summary"`. The **pre-commit** hook runs automatically: the no-plaintext-email check, and ruff lint and format on the staged Python files. If it fails, it says what to fix.
5. **Full check.** `make check-full` (or `python scripts/dev.py check-full`) runs everything: no-email, ruff, mypy, bandit, and the whole pytest suite with the 80% coverage gate. The **pre-push** hook runs this for you on `git push`.
6. **Pull request.** Title `DSYNC-123 type(scope): summary`; fill the template's Jira field. Paste the final `check-full: PASSED` line (and the pytest summary line above it) into the PR. A change lands when the PR's CI gate is green **and** the full local check is green and quoted.

## What each check runs

| Command | Runs | When |
|---|---|---|
| pre-commit hook | `scripts/check_no_emails.py`; `ruff check` and `ruff format --check` on staged `.py` files | every `git commit` |
| `make check` | `ruff check` and `ruff format --check` on `src/ tests/ scripts/`; pytest on the tests mapped from changed files | while you work |
| `make check-full` / pre-push hook | no-email, ruff, `mypy src/ --exclude src/ui_flet`, `bandit -r src/ -q -c pyproject.toml`, `pytest tests/ --cov=src --cov-fail-under=80` | before every push |
| PR on GitHub | the fast gate: no-email, ruff, mypy, bandit, config validation, `python scripts/dev.py select gate` | every PR push |
| `main` on GitHub | the full suite with coverage | after every merge |

How `make check` picks tests: a changed `tests/test_*.py` runs itself; a changed `src/` module runs every test file that imports it; any other changed file (a doc, a workflow, a script, a mapping) runs the test files that name it. A change under `src/` or `config/` also runs the PR gate (contract, config and golden-snapshot tests). A change to `tests/conftest.py`, `tests/_pins.py`, `pyproject.toml` or a requirements file can affect any test, so `check` says to run `check-full`. See what it picks with `python scripts/dev.py select changed`.

If `pytest-xdist` is installed, both checks spread the tests across CPU cores (`-n auto`).

## Emergency skip

When you must push right now (an urgent revert, a broken machine):

```
DISTRICTSYNC_SKIP_PREPUSH=1 git push
```

In PowerShell: `$env:DISTRICTSYNC_SKIP_PREPUSH="1"; git push; Remove-Item Env:DISTRICTSYNC_SKIP_PREPUSH`.

The hook prints that it was skipped. The land gate still needs a green `make check-full`, quoted in the PR, so run it as soon as you can. `git commit --no-verify` and `git push --no-verify` also skip the hooks, silently; CI's gate still runs the no-email scan.

## Running the app locally

Never run the app or CLI without `DISTRICTSYNC_DATA_DIR` pointing at a scratch folder: a bare run writes the real profile's log and history. Tests do not need it; `tests/conftest.py` isolates them.
