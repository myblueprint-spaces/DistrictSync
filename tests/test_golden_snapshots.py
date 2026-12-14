"""Row-level golden output snapshots for EVERY bundled config (DSYNC-131).

``tests/test_contract.py`` pins the SHAPE of every bundled config's output (which CSVs, column
order, BOM); this module pins the VALUES. Each bundled config is run against the synthetic input
its contract fixture builds (``test_contract._DISTRICT_SETUP`` — reused, never copied; no real
district data, no PII) under a frozen clock, and every entity CSV it writes is compared with the
committed copy under ``tests/snapshots/golden/<config>/`` (same relative layout as the run's
output dir: rostering CSVs in ``csv/``, standalone feeds at the top level). A change made for one
district that moves another district's output fails here, naming the config and the file.

The comparison is byte-for-byte after exactly ONE normalization:

* **Line endings** — ``DataLoader`` writes with pandas' default line terminator, which is
  ``os.linesep`` (CRLF on Windows, LF on Linux; CI runs the suite on both). Actual bytes have
  ``\\r\\n`` folded to ``\\n`` before comparing; the goldens are stored with LF (``.gitattributes``
  keeps them LF on every checkout).

What is deliberately NOT compared: the ``acsv_<district>_<date>.zip`` (its name carries
``date.today()`` and its entries carry write timestamps; it bundles the very CSVs compared here).

Intended change → ``python scripts/regen_golden.py [--config X]`` (or ``make regen-golden``) →
review the snapshot diff in the PR. See ``docs/developer/testing.md`` "Golden output snapshots".

The frozen SD74 regression (``test_regression_sd74.py``) is separate and stays as it is: it runs a
FROZEN config copy against a richer input; these goldens run the LIVE configs.
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config.loader import available_configs
from src.etl import output_layout
from src.main import main
from src.utils.paths import bundle_mappings_dir
from tests._pins import BUNDLED_CONFIG_COUNT
from tests.test_contract import _DISTRICT_SETUP

GOLDEN_ROOT = Path(__file__).parent / "snapshots" / "golden"

#: Set (by ``scripts/regen_golden.py``) to REWRITE the goldens instead of comparing. Refused
#: under CI, so a stray export can never turn the gate into a rubber stamp.
REGEN_ENV = "DISTRICTSYNC_REGEN_GOLDEN"

#: The pinned clock: mid school year 2025/2026, the year every contract fixture's rows carry,
#: so active-status and school-year logic resolve the same way on every day the suite runs.
_FROZEN_NOW = datetime(2026, 1, 15, 12, 0)


class _FrozenClock(datetime):
    """``datetime`` whose ``now()`` is :data:`_FROZEN_NOW`; ``strptime`` and friends stay real."""

    @classmethod
    def now(cls, tz=None):  # noqa: ARG003 — signature parity with datetime.now
        return _FROZEN_NOW


def _bundled_configs() -> list[str]:
    return available_configs(bundle_mappings_dir())


def _entity_csvs(output_dir: Path) -> dict[str, bytes]:
    """Every entity CSV under ``output_dir``, keyed by POSIX path relative to it."""
    found = [*output_dir.glob("*.csv"), *(output_dir / output_layout.ROSTERING_SUBDIR).glob("*.csv")]
    return {p.relative_to(output_dir).as_posix(): p.read_bytes() for p in sorted(found)}


def _normalise(raw: bytes) -> bytes:
    """The ONE normalization (see the module docstring): CRLF → LF."""
    return raw.replace(b"\r\n", b"\n")


def _differences(actual: dict[str, bytes], golden: dict[str, bytes]) -> list[str]:
    """Human-readable differences between a run's CSVs and the goldens; empty when they match."""
    problems = [f"missing from the run (golden has it): {name}" for name in sorted(golden.keys() - actual.keys())]
    problems += [f"not in the goldens (run wrote it): {name}" for name in sorted(actual.keys() - golden.keys())]
    for name in sorted(actual.keys() & golden.keys()):
        got, want = _normalise(actual[name]), golden[name]
        if got == want:
            continue
        got_lines, want_lines = got.split(b"\n"), want.split(b"\n")
        first = next(
            (i for i, (g, w) in enumerate(zip(got_lines, want_lines, strict=False)) if g != w),
            min(len(got_lines), len(want_lines)),
        )
        problems.append(
            f"{name}: differs from line {first + 1} "
            f"(golden {len(want_lines)} lines, run {len(got_lines)})\n"
            f"    golden: {want_lines[first] if first < len(want_lines) else b'<EOF>'!r}\n"
            f"    run:    {got_lines[first] if first < len(got_lines) else b'<EOF>'!r}"
        )
    return problems


def _write_goldens(config: str, actual: dict[str, bytes]) -> None:
    target = GOLDEN_ROOT / config
    if target.exists():
        shutil.rmtree(target)
    for name, raw in actual.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_normalise(raw))


def _run(config: str, tmp_path: Path) -> dict[str, bytes]:
    input_dir, output_dir = tmp_path / "input", tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()
    _DISTRICT_SETUP[config](input_dir)
    with patch("src.etl.transformers.base.datetime", _FrozenClock):
        main(config, str(input_dir), str(output_dir))
    return _entity_csvs(output_dir)


@pytest.mark.regression
@pytest.mark.parametrize("config", _bundled_configs())
def test_output_matches_golden(config: str, tmp_path: Path) -> None:
    actual = _run(config, tmp_path)
    assert actual, f"[{config}] the run wrote no entity CSV — nothing to compare"
    if os.environ.get(REGEN_ENV):
        assert not os.environ.get("CI"), f"{REGEN_ENV} is set under CI — goldens are never rewritten there"
        _write_goldens(config, actual)
        return
    golden_dir = GOLDEN_ROOT / config
    assert golden_dir.is_dir(), f"[{config}] has no goldens — run: python scripts/regen_golden.py --config {config}"
    problems = _differences(actual, _entity_csvs(golden_dir))
    assert not problems, (
        f"[{config}] output no longer matches tests/snapshots/golden/{config}/:\n  "
        + "\n  ".join(problems)
        + "\nIf the change is INTENDED: python scripts/regen_golden.py --config "
        + config
        + " and review the snapshot diff in the PR."
    )


# --------------------------------------------------------------------------- #
# Parity: every bundled config has goldens, and every golden dir is a config   #
# --------------------------------------------------------------------------- #
def _parity_problems(configs: list[str], golden_root: Path) -> list[str]:
    dirs = {p.name for p in golden_root.iterdir() if p.is_dir()} if golden_root.is_dir() else set()
    problems = [f"no golden dir for bundled config: {c}" for c in sorted(set(configs) - dirs)]
    problems += [f"golden dir for no bundled config: {d}" for d in sorted(dirs - set(configs))]
    problems += [
        f"golden dir has no CSV: {c}" for c in sorted(set(configs) & dirs) if not _entity_csvs(golden_root / c)
    ]
    return problems


def test_every_bundled_config_has_goldens_and_vice_versa() -> None:
    configs = _bundled_configs()
    assert len(configs) == BUNDLED_CONFIG_COUNT
    assert _parity_problems(configs, GOLDEN_ROOT) == []


def test_parity_check_sees_a_missing_an_orphan_and_an_empty_golden_dir(tmp_path: Path) -> None:
    """Positive twin of the parity test: the checker reports each kind of gap it exists for."""
    (tmp_path / "a" / "csv").mkdir(parents=True)
    (tmp_path / "a" / "csv" / "Students.csv").write_bytes(b"x\n")
    (tmp_path / "b").mkdir()
    (tmp_path / "orphan").mkdir()
    assert _parity_problems(["a", "b", "c"], tmp_path) == [
        "no golden dir for bundled config: c",
        "golden dir for no bundled config: orphan",
        "golden dir has no CSV: b",
    ]


def test_every_config_has_a_contract_fixture() -> None:
    """The goldens ride the contract fixtures; a config without one would KeyError, not skip."""
    assert set(_bundled_configs()) == set(_DISTRICT_SETUP)


def test_differences_sees_a_one_byte_value_change_and_ignores_only_line_endings() -> None:
    """Positive twin of the golden comparison: a changed value, a missing and an extra file are
    reported; a CRLF-only difference (the one documented normalization) is not."""
    golden = {"csv/Students.csv": b"\xef\xbb\xbfID,Grade\nS1,10\n"}
    assert _differences({"csv/Students.csv": b"\xef\xbb\xbfID,Grade\r\nS1,10\r\n"}, golden) == []
    changed = _differences({"csv/Students.csv": b"\xef\xbb\xbfID,Grade\nS1,11\n"}, golden)
    assert len(changed) == 1 and "differs from line 2" in changed[0]
    assert _differences({"csv/Staff.csv": b"x\n"}, golden) == [
        "missing from the run (golden has it): csv/Students.csv",
        "not in the goldens (run wrote it): csv/Staff.csv",
    ]


def test_the_regen_script_targets_this_module_and_its_switch() -> None:
    """``scripts/regen_golden.py`` restates the test node id and :data:`REGEN_ENV`; tie both back."""
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "regen_golden.py"
    spec = importlib.util.spec_from_file_location("regen_golden", script)
    assert spec is not None and spec.loader is not None
    regen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(regen)
    assert f"tests/{Path(__file__).name}::{test_output_matches_golden.__name__}" == regen.TEST
    assert GOLDEN_ROOT.relative_to(Path(__file__).resolve().parents[1]).as_posix() == regen.GOLDEN
    assert f'"{REGEN_ENV}"' in script.read_text(encoding="utf-8")
