#!/usr/bin/env python3
"""Local developer gates (DSYNC-132): one command each, the same on Windows, macOS and Linux.

The developer runs the full suite and every check LOCALLY; CI runs only a fast gate on a
pull request and the full suite after the merge (docs/developer/ci-costs.md). So this file
is where the real gates live. ``make <target>`` wraps each subcommand; on a machine
without ``make`` (a stock Windows box) run ``python scripts/dev.py <subcommand>`` instead.

    setup       install the dev requirements and point git at the tracked hooks (.githooks/)
    check       quick: ruff, then only the tests that the changed files map to
    check-full  the full local gate: no-email, ruff, mypy, bandit, full pytest + 80% coverage
                (config validation, the Windows leg and the drift matrix stay CI's)
    select      print the selected test files: ``select changed``, ``select gate`` or ``select pr``

``select gate`` is THE list of the high-value cross-district tests. ``select pr`` is what a
pull request runs on CI (ci.yml calls it): the gate plus the tests mapped from the files the
PR changes, or ``tests/`` (the whole suite) when a change can reach any test. So the PR gate
and ``make check`` share one selector and cannot drift apart.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

HOOKS_PATH = ".githooks"

# The pull request's test gate: the high-value cross-district tests. Every bundled config
# is exercised by these (contract shape, config load + validation, the count pin), plus
# every test file carrying the golden-snapshot marker (``regression``), so a new snapshot
# file joins the gate by declaring the marker, with no edit here.
GATE_FILES: tuple[str, ...] = (
    "tests/test_contract.py",
    "tests/test_ci_workflow_shape.py",
    "tests/test_dev_script.py",
)
GATE_GLOBS: tuple[str, ...] = ("test_config*.py",)
GOLDEN_MARKER = re.compile(r"pytest\.mark\.regression\b|pytestmark\s*=.*\bregression\b")

# A change to one of these can break any test, so `check` cannot pick a subset: it runs the
# gate and tells the developer to run check-full.
BROAD_FILES = frozenset(
    {
        "tests/conftest.py",
        "tests/_pins.py",
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "requirements-updater.txt",
    }
)

FULL_PYTEST = ["-m", "pytest", "tests/", "-q", "--cov=src", "--cov-report=term-missing", "--cov-fail-under=80"]


def _git(*args: str) -> list[str]:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)  # noqa: S603,S607
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _base_ref() -> str | None:
    for ref in ("origin/main", "main"):
        found = _git("merge-base", "HEAD", ref)
        if found:
            return found[0]
    return None


def changed_files() -> list[str]:
    """Every file this branch touches: committed since main, staged, unstaged and untracked."""
    paths: set[str] = set()
    base = _base_ref()
    if base:
        paths.update(_git("diff", "--name-only", base, "HEAD"))
    paths.update(_git("diff", "--name-only", "--cached"))
    paths.update(_git("diff", "--name-only"))
    paths.update(_git("ls-files", "--others", "--exclude-standard"))
    return sorted(p.replace("\\", "/") for p in paths)


def gate_tests(tests_dir: Path = TESTS) -> list[str]:
    """The pull request's test gate, as repo-relative paths that exist."""
    found: set[str] = {f for f in GATE_FILES if (tests_dir.parent / f).is_file()}
    for pattern in GATE_GLOBS:
        found.update(f"tests/{p.name}" for p in tests_dir.glob(pattern))
    for path in tests_dir.glob("test_*.py"):
        if GOLDEN_MARKER.search(path.read_text(encoding="utf-8", errors="replace")):
            found.add(f"tests/{path.name}")
    return sorted(found)


def _module_patterns(rel: str) -> list[re.Pattern[str]]:
    """Regexes that find an import of the module at ``rel`` (``src/a/b.py``)."""
    parts = list(Path(rel).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    dotted = ".".join(parts)
    pats = [re.compile(rf"\b{re.escape(dotted)}\b")]
    if len(parts) > 1:
        parent, name = ".".join(parts[:-1]), parts[-1]
        pats.append(re.compile(rf"from\s+{re.escape(parent)}\s+import\s+[^\n]*\b{re.escape(name)}\b"))
    return pats


def select_for_changes(changed: Iterable[str], tests_dir: Path = TESTS) -> tuple[list[str], bool]:
    """Map changed files to the test files that exercise them.

    Returns ``(tests, broad)``. ``broad`` is True when a change can reach any test (conftest,
    pins, dependencies): then the caller should run the full suite.
    """
    sources = {p: p.read_text(encoding="utf-8", errors="replace") for p in sorted(tests_dir.glob("test_*.py"))}
    selected: set[str] = set()
    broad = False
    touches_product = False
    for rel in changed:
        if rel in BROAD_FILES:
            broad = True
            continue
        path = Path(rel)
        if rel.startswith("tests/") and path.name.startswith("test_") and path.suffix == ".py":
            if (tests_dir.parent / rel).is_file():
                selected.add(rel)
            continue
        if rel.startswith(("src/", "config/", "tests/")):
            # tests/ helpers and fixtures (snapshots, contract schema) feed the cross-district
            # tests too, so they add the gate like product code does.
            touches_product = True
        hits: set[str] = set()
        if rel.startswith(("src/", "tests/")) and path.suffix == ".py":
            pats = _module_patterns(rel)
            hits.update(f"tests/{p.name}" for p, text in sources.items() if any(x.search(text) for x in pats))
            hits.update(f"tests/{p.name}" for p in tests_dir.glob(f"test_{path.stem.lstrip('_')}*.py"))
        # Any file (a doc, a workflow, a script, a mapping, a fixture): the tests that name it
        # by its repo-relative path or its file name.
        needles = {rel, path.name}
        hits.update(f"tests/{p.name}" for p, text in sources.items() if any(n in text for n in needles))
        if not hits and rel.startswith(("src/", "tests/")):
            # Nothing names it, so nothing proves it: never report a green that tested nothing.
            broad = True
        selected.update(hits)
    if touches_product or broad:
        selected.update(gate_tests(tests_dir))
    return sorted(selected), broad


def check_env(environ: Mapping[str, str]) -> dict[str, str]:
    """*environ* without git's repo-local variables (``git rev-parse --local-env-vars``).

    Git exports ``GIT_DIR`` and friends to hooks. A check run from the pre-push hook would
    pass them to every test, and a test that runs ``git init`` in a scratch folder would
    then re-initialise THIS repository instead (DSYNC-142).
    """
    local = set(
        subprocess.run(  # noqa: S603,S607 - fixed argv, no shell
            ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True
        ).stdout.split()
    )
    return {k: v for k, v in environ.items() if k not in local}


def _run(label: str, cmd: Sequence[str]) -> bool:
    print(f"\n==> {label}: {' '.join(cmd)}", flush=True)
    return subprocess.run(list(cmd), cwd=ROOT, check=False, env=check_env(os.environ)).returncode == 0  # noqa: S603


def _have_xdist() -> bool:
    try:
        import xdist  # noqa: F401
    except ImportError:
        return False
    return True


def cmd_setup() -> int:
    ok = _run("install dev requirements", [sys.executable, "-m", "pip", "install", "-r", "requirements-dev.txt"])
    ok = _run("point git at the tracked hooks", ["git", "config", "core.hooksPath", HOOKS_PATH]) and ok
    if ok:
        print("\nsetup done: commits now run .githooks/pre-commit, pushes run .githooks/pre-push (check-full).")
    return 0 if ok else 1


def cmd_check() -> int:
    py = sys.executable
    ok = _run("ruff check", [py, "-m", "ruff", "check", "src/", "tests/", "scripts/"])
    ok = _run("ruff format --check", [py, "-m", "ruff", "format", "--check", "src/", "tests/", "scripts/"]) and ok
    tests, broad = select_for_changes(changed_files())
    if broad:
        print("\nNOTE: a change here can reach tests this check cannot pick (a shared test file, a dependency,")
        print("or a file no test names). Only `check-full` covers it: run it before you push.")
    if tests:
        extra = ["-n", "auto"] if _have_xdist() and len(tests) > 3 else []
        ok = _run(f"pytest ({len(tests)} files)", [py, "-m", "pytest", "-q", *extra, *tests]) and ok
    else:
        print("\nno tests map to the changed files")
    print("\ncheck: " + ("PASSED" if ok else "FAILED"))
    return 0 if ok else 1


def cmd_check_full() -> int:
    py = sys.executable
    steps: list[tuple[str, list[str]]] = [
        ("no plaintext email", [py, "scripts/check_no_emails.py"]),
        ("ruff check", [py, "-m", "ruff", "check", "src/", "tests/", "scripts/"]),
        ("ruff format --check", [py, "-m", "ruff", "format", "--check", "src/", "tests/", "scripts/"]),
        ("mypy", [py, "-m", "mypy", "src/", "--exclude", "src/ui_flet"]),
        ("bandit", [py, "-m", "bandit", "-r", "src/", "-q", "-c", "pyproject.toml"]),
        ("full pytest + coverage", [py, *FULL_PYTEST, *(["-n", "auto"] if _have_xdist() else [])]),
    ]
    failed = [label for label, cmd in steps if not _run(label, cmd)]
    print("\ncheck-full: " + ("PASSED" if not failed else "FAILED: " + ", ".join(failed)))
    return 0 if not failed else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup")
    sub.add_parser("check")
    sub.add_parser("check-full")
    sel = sub.add_parser("select")
    sel.add_argument("which", choices=["changed", "gate", "pr"])
    args = parser.parse_args(argv)
    if args.command == "setup":
        return cmd_setup()
    if args.command == "check":
        return cmd_check()
    if args.command == "check-full":
        return cmd_check_full()
    if args.which == "gate":
        tests = gate_tests()
    else:
        tests, broad = select_for_changes(changed_files())
        if args.which == "pr":
            tests = ["tests/"] if broad else sorted(set(tests) | set(gate_tests()))
    print("\n".join(tests))
    return 0


if __name__ == "__main__":
    if shutil.which("git") is None:
        sys.exit("git is not on PATH")
    sys.exit(main())
