#!/usr/bin/env python3
"""Which optional CI legs a change needs (DSYNC-133). Stdlib only.

ci.yml runs the Windows pytest leg and the schema-drift matrix only when they can find
something: always on a tag or a manual dispatch, and otherwise only when the diff touches
a path in the lists below. Minutes are billed once the repo is private (Windows at 2x), and
the developer's own ``make check-full`` runs on Windows anyway (docs/developer/ci-costs.md).

    python scripts/ci_changes.py BASE HEAD      prints ``windows=true|false`` and ``drift=true|false``

A BASE that is empty, all zeros (a new ref) or unknown to git means "cannot tell", so every
leg runs: the safe direction is to run, never to skip.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A change under any of these prefixes can break a test that only runs on Windows (DPAPI,
# winreg, Task Scheduler COM, the elevated child, Windows paths), or the CI setup itself.
WINDOWS_PREFIXES: tuple[str, ...] = (
    "src/scheduler/",
    "src/utils/",
    "src/sftp/",
    "src/update/",
    "src/main.py",
    "src/config/app_config.py",
    "src/ui_flet/relaunch.py",
    "src/ui_flet/convert_output.py",
    "src/ui_flet/geometry.py",
    "src/etl/loader.py",  # os.replace semantics differ on Windows
    "tests/conftest.py",
    "requirements",
    "pyproject.toml",
    ".github/workflows/ci.yml",
    "scripts/ci_changes.py",
)

# A changed test file that carries a Windows-only test (a skipif on a non-Windows platform)
# also needs the Windows leg: CI runs that test nowhere else. Read from the file itself, so
# a new Windows-only test needs no edit here.
WINDOWS_ONLY_TEST = re.compile(
    r"skipif\(\s*(?:sys\.platform\s*!=\s*[\"']win32[\"']|not\s+sys\.platform\.startswith\(\s*[\"']win"
    r"|os\.name\s*!=\s*[\"']nt[\"'])"
)

# A change under any of these can change what the drift matrix proves: the pipeline, the
# config model, a bundled mapping, or the matrix and its contract fixtures.
DRIFT_PREFIXES: tuple[str, ...] = (
    "src/etl/",
    "src/config/",
    "config/mappings/",
    "tests/test_schema_drift_matrix.py",
    "tests/test_contract.py",
    "tests/contract_schema.py",
    "tests/snapshots/",
    "requirements",
    "pyproject.toml",
    ".github/workflows/ci.yml",
    "scripts/ci_changes.py",
)


def legs_for(paths: Iterable[str] | None) -> dict[str, bool]:
    """``None`` means the diff is unknown: run every leg."""
    if paths is None:
        return {"windows": True, "drift": True}
    files = [p.replace("\\", "/") for p in paths]
    return {
        "windows": any(f.startswith(WINDOWS_PREFIXES) or _has_windows_only_test(f) for f in files),
        "drift": any(f.startswith(DRIFT_PREFIXES) for f in files),
    }


def _has_windows_only_test(rel: str) -> bool:
    if not (rel.startswith("tests/") and rel.endswith(".py")):
        return False
    path = ROOT / rel
    if not path.is_file():
        return False
    return WINDOWS_ONLY_TEST.search(path.read_text(encoding="utf-8", errors="replace")) is not None


def changed_paths(base: str, head: str) -> list[str] | None:
    if not base or set(base) == {"0"}:
        return None
    proc = subprocess.run(  # noqa: S603,S607 - fixed argv, SHAs from the event payload
        ["git", "diff", "--name-only", base, head], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        return None
    return [line for line in proc.stdout.splitlines() if line.strip()]


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    for name, value in legs_for(changed_paths(argv[0], argv[1])).items():
        print(f"{name}={'true' if value else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
