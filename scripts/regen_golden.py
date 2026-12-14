"""Rewrite the golden output snapshots under ``tests/snapshots/golden/`` (DSYNC-131).

    python scripts/regen_golden.py                    # every bundled config
    python scripts/regen_golden.py --config sd40myedbc [--config sd60myedbc ...]

Runs ``tests/test_golden_snapshots.py::test_output_matches_golden`` with
``DISTRICTSYNC_REGEN_GOLDEN=1``, so the goldens are produced by exactly the code path that checks
them — inside pytest, where ``tests/conftest.py`` isolates the user profile (no real
``history.db`` / log is touched). Then prints ``git status`` for the snapshot dir: review that
diff, and commit it with the change that caused it. Use only for an INTENDED output change.
"""

from __future__ import annotations

import argparse
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEST = "tests/test_golden_snapshots.py::test_output_matches_golden"
GOLDEN = "tests/snapshots/golden"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", action="append", default=[], help="bundled config id; repeatable (default: all)")
    args = parser.parse_args(argv)
    if os.environ.get("CI"):
        print("refusing: goldens are never regenerated under CI", file=sys.stderr)
        return 2
    targets = [f"{TEST}[{c}]" for c in args.config] or [TEST]
    env = {**os.environ, "DISTRICTSYNC_REGEN_GOLDEN": "1"}
    code = subprocess.call(  # nosec B603
        [sys.executable, "-m", "pytest", *targets, "-q", "-p", "no:cacheprovider"], cwd=REPO, env=env
    )
    if code != 0:
        return code
    subprocess.call(["git", "status", "--short", "--", GOLDEN], cwd=REPO)  # nosec B603 B607
    print(f"Review the diff (git diff -- {GOLDEN}) and commit it with the change that caused it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
