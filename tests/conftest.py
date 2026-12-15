"""
Shared fixtures for DistrictSync tests.

All data is synthetic — no real student PII.
Fixtures are designed to exercise every code path in the transformer.

Suite-wide isolation (D3): an autouse fixture (``isolated_user_profile``)
redirects the single deep app-data seam ``paths.user_data_dir`` into a per-test
tmp dir, swaps a suite-wide in-memory keyring backend, and restores/close logging
handlers on teardown. This is *redirect-the-seams* isolation — it holds only
while writes route through the patched seam; ``test_isolation_canary`` is the
tripwire that proves the real user profile stays untouched, not a mechanical
guarantee.
"""

import contextlib
import importlib.util
import logging
import os
import sys
from pathlib import Path
from types import ModuleType

import keyring
import pandas as pd
import pytest
import yaml
from keyring.backend import KeyringBackend

from src.etl.transformer import DataTransformer
from src.utils.paths import _DATA_DIR_ENV_VAR, _platform_data_dir, reset_data_dir_pin


def _drop_repo_local_git_variables() -> None:
    """Remove git's repo-local variables (``GIT_DIR`` and friends) for the whole run.

    Git exports them to hooks; a test that runs ``git init`` in a tmp folder would then act
    on the REAL repository (DSYNC-142 set ``core.bare=true`` and ``user.name=t`` in the
    shared ``.git/config``). Done at import, before any test or xdist worker starts.
    """
    import subprocess

    local = subprocess.run(  # noqa: S603,S607 - fixed argv, no shell
        ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True
    ).stdout.split()
    for name in local:
        os.environ.pop(name, None)


_drop_repo_local_git_variables()

# ---------------------------------------------------------------------------
# The standalone CI smoke script, loaded ONCE by path and registered in
# sys.modules so any test module can plainly ``import ci_flet_pack_smoke``.
# ``scripts/`` is not an importable package, and the script deliberately never
# imports ``src`` — the marker/seam PARITY tests (which pin its constants to the
# src code that emits them) are the only thing keeping the two in step, so they
# must all reach the same loaded module. Cheap: the module body is constants and
# function defs over stdlib imports only (psutil/pefile are function-local).
# ---------------------------------------------------------------------------
_CI_SMOKE_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ci_flet_pack_smoke.py"


def _load_ci_smoke_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_flet_pack_smoke", _CI_SMOKE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register BEFORE exec (the canonical importlib recipe): `@dataclass` resolves
    # `cls.__module__` through `sys.modules`, so an unregistered path-load blows up
    # on any dataclass in the script.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_CI_SMOKE_MODULE = _load_ci_smoke_module()


@pytest.fixture(scope="session")
def ci_smoke_module() -> ModuleType:
    """The loaded ``scripts/ci_flet_pack_smoke.py`` (see the module-level note above)."""
    return _CI_SMOKE_MODULE


def pytest_configure(config: pytest.Config) -> None:
    # Step 0 of the real resolution ladder is the DISTRICTSYNC_DATA_DIR override
    # (src/utils/paths.py). Clear it for the WHOLE session, before any fixture —
    # including session/module-scoped ones — can resolve a profile: the per-test
    # ``monkeypatch.delenv`` in ``isolated_user_profile`` runs too late to protect
    # a higher-scoped fixture, and a developer or CI shell that exports it (the exe
    # smokes do) would otherwise redirect a test run's profile out from under us.
    os.environ.pop(_DATA_DIR_ENV_VAR, None)
    config.addinivalue_line(
        "markers",
        "real_user_data_dir: opt out of the autouse user_data_dir isolation so a "
        "test exercises the REAL paths.user_data_dir implementation (used by "
        "test_paths.py, which is the guard for that seam).",
    )


# ---------------------------------------------------------------------------
# Real-profile baseline — captured at conftest IMPORT (before any test runs and
# before any seam is patched), via Path.home() / _platform_data_dir() which the
# isolation fixture never patches at import time. The canary compares against this
# to prove a whole pytest run leaves the real profile byte-untouched.
#
# BOTH real locations are watched (plan 0049 S-1a-i): the legacy ~/.districtsync AND
# the platform dir (%LOCALAPPDATA%\DistrictSync), which the tripwire did not watch
# before — every install since v3.5.0 keeps its profile there, so a seam that stopped
# being redirected would have leaked into the location nobody was checking.
# ---------------------------------------------------------------------------

_REAL_PROFILE_DIRS = {"legacy": Path.home() / ".districtsync", "platform": _platform_data_dir()}
_REAL_PROFILE_FILES = ("config.json", "etl_tool.log", "history.db")


def _snapshot_mtime(path: Path) -> int | None:
    """Return the file's mtime in nanoseconds, or None if it does not exist."""
    return path.stat().st_mtime_ns if path.exists() else None


_REAL_PROFILE_BASELINE: dict[str, tuple[Path, int | None]] = {
    f"{label}/{name}": (directory / name, _snapshot_mtime(directory / name))
    for label, directory in _REAL_PROFILE_DIRS.items()
    for name in _REAL_PROFILE_FILES
}


@pytest.fixture
def real_profile_baseline() -> dict[str, tuple[Path, int | None]]:
    """The pristine real-profile snapshot captured at conftest import (for the canary)."""
    return _REAL_PROFILE_BASELINE


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Session-END real-profile assertion (0029 deferral, closed 2026-07-16).

    The mid-suite canary (tests/test_isolation_canary.py) can miss a fixture leak
    in any test scheduled AFTER it; this teardown re-checks the byte-untouched
    invariant once ALL tests have run. A drift marks the whole session failed.
    """
    drifted = [
        str(path)
        for _name, (path, baseline_mtime) in _REAL_PROFILE_BASELINE.items()
        if _snapshot_mtime(path) != baseline_mtime
    ]
    if drifted:
        session.exitstatus = 1
        print(
            f"\nREAL-PROFILE LEAK: {', '.join(drifted)} changed during the test session — "
            "a fixture failed to isolate the user profile (see tests/conftest.py)."
        )


# ---------------------------------------------------------------------------
# Autouse isolation — redirect every user-profile write into a tmp dir + guard
# the real one.
# ---------------------------------------------------------------------------


class _InMemoryKeyring(KeyringBackend):
    """Suite-wide in-memory keyring so no test touches the real OS credential store.

    Belt-and-suspenders: even a test that forgets to mock keyring stores into this
    dict, never the Windows Credential Manager / macOS Keychain / Secret Service.
    Local mocks that assert specific keyring calls still layer on top of it.
    """

    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


def _close_and_restore_handlers(logger_obj: logging.Logger, snapshot: list[logging.Handler]) -> None:
    """Close any FileHandler a test added (not in the snapshot) and restore the snapshot.

    ``get_logger()`` reconfigures root/etl via ``fileConfig``, attaching a
    RotatingFileHandler to the isolated log; an open handle blocks tmp_path cleanup
    on Windows, so close the ones we added before restoring the pre-test handler set.
    """
    for handler in logger_obj.handlers[:]:
        if handler not in snapshot and isinstance(handler, logging.FileHandler):
            # Defensive: teardown must not raise even if a handler is already closed.
            with contextlib.suppress(Exception):
                handler.close()
    logger_obj.handlers[:] = snapshot


@pytest.fixture(autouse=True)
def isolated_user_profile(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect the deep ``paths.user_data_dir`` seam into a per-test tmp dir + guard.

    AppConfig, the logger sink, custom mappings, and (Slice 4b) the run store all
    resolve through ``paths.user_data_dir()`` at call time, so patching that single
    seam isolates every user-profile write. Also swaps an in-memory keyring backend
    and restores/close logging handlers on teardown.

    Tests marked ``real_user_data_dir`` opt out of the ``user_data_dir`` patch (they
    test the real seam itself, redirecting ``Path.home`` instead) but still get
    keyring + logging isolation.

    Returns the isolated ``.districtsync`` directory so tests can assert writes
    landed there. HONEST SCOPE: the guarantee holds only while writes route through
    the patched seam — the canary is the tripwire, not a mechanical impossibility.
    """
    data_dir = tmp_path / ".districtsync"

    # Step 0 of the real resolution ladder is the DISTRICTSYNC_DATA_DIR override
    # (src/utils/paths.py). ``pytest_configure`` already clears it session-wide;
    # this per-test delenv also UNDOES any leak from a test that set it itself,
    # for the ``real_user_data_dir`` tests that drive the real seam.
    monkeypatch.delenv(_DATA_DIR_ENV_VAR, raising=False)

    # Plan 0049 S-1a-i: ``user_data_dir()`` now MEMOISES its answer for the process, and
    # the machine-scope switch is consulted while resolving it. Two consequences for every
    # test, both handled here so the default is exactly today's behaviour:
    #   * clear the pin on entry AND teardown — a pinned tmp profile must not survive into
    #     the next test, and a pin taken before this fixture ran must not survive into it;
    #   * force the switch OFF, so no test's answer depends on whether the machine running
    #     it happens to have HKLM\SOFTWARE\DistrictSync set (the machine-scope tests in
    #     test_paths.py drive the seams themselves and override this).
    monkeypatch.setattr("src.utils.paths._machine_switch_on", lambda: False)
    reset_data_dir_pin()

    def _fake_user_scope_data_dir(*, create: bool) -> Path:
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir

    if request.node.get_closest_marker("real_user_data_dir") is None:
        # Patch the DEEP seam, not ``user_data_dir`` itself: the pin resolves THROUGH
        # ``_user_scope_data_dir``, so patching only the public function would leave the
        # real ladder (and ``handshake_dir``) resolving the real profile while the
        # headline truth table still went green.
        monkeypatch.setattr("src.utils.paths._user_scope_data_dir", _fake_user_scope_data_dir)
        # Belt-and-suspenders for the relocation seam (Slice 11): migration bypasses
        # ``user_data_dir`` and resolves the platform/legacy dirs directly, so redirect
        # BOTH into (non-existent) tmp paths. A stray ``migrate_legacy_data_dir()`` in a
        # non-marked test then sees no legacy dir → no-op, and can never touch the real
        # ~/.districtsync. Tests exercising the real relocation opt out via the marker
        # and drive these seams themselves (see test_paths.py).
        monkeypatch.setattr("src.utils.paths._platform_data_dir", lambda: tmp_path / "platform" / "DistrictSync")
        monkeypatch.setattr("src.utils.paths._legacy_data_dir", lambda: tmp_path / "legacy_home" / ".districtsync")

    real_keyring = keyring.get_keyring()
    keyring.set_keyring(_InMemoryKeyring())

    root = logging.getLogger()
    etl = logging.getLogger("etl")
    root_snapshot = root.handlers[:]
    etl_snapshot = etl.handlers[:]

    try:
        yield data_dir
    finally:
        reset_data_dir_pin()
        keyring.set_keyring(real_keyring)
        _close_and_restore_handlers(root, root_snapshot)
        _close_and_restore_handlers(etl, etl_snapshot)


# ---------------------------------------------------------------------------
# Transformer instance
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_district_catalog() -> None:
    """Suite-wide isolation for the session-memoised district catalog (plan 0038 S5).

    ``mapping_catalog.catalog()`` caches the parsed configs for the life of the process — a
    deliberate ~210 ms saving on the launch path, and a cross-test leak if left alone: a test
    that monkeypatches ``available_configs`` / ``load_config`` / a fixture ``config_dir``
    would silently read a previous test's build and pass (or fail) for the wrong reason.

    The same shape as the existing ``isolated_user_profile`` guarantee (D3): global state a
    test can reach gets reset around every test, on BOTH sides, so neither a leaked entry
    coming in nor one going out can make an assertion mean something it doesn't.
    """
    from src.ui_flet.mapping_catalog import reset_catalog_cache

    reset_catalog_cache()
    yield
    reset_catalog_cache()


@pytest.fixture(autouse=True)
def _no_real_uac(monkeypatch: pytest.MonkeyPatch) -> None:
    """HARD test-safety guard (Plan 0029 D5): no test may ever fire a real Windows UAC prompt.

    Patches the lowest ``ShellExecuteEx("runas")`` seam so an accidental self-elevation
    attempt in a test — e.g. a ``register_task(run_as_password=...)`` call that mocks
    ``subprocess.run`` but forgets ``is_elevated`` on a non-elevated Windows dev host —
    degrades to a fast "declined" outcome (``ERROR_CANCELLED`` 1223) instead of a real UAC
    dialog / real scheduled-task registration. Tests that exercise the outcome mapping
    override this seam themselves; the elevation-flow tests replace
    ``run_elevated_powershell`` entirely. Inert on non-Windows (the real call is guarded).
    """
    from src.scheduler import elevation, windows

    monkeypatch.setattr(elevation, "_shell_execute_runas", lambda file, params: (0, 1223))
    # DSYNC-119: an ALREADY-elevated process runs elevated ops in a DIRECT, detached child (``windows.run_elevated_op``
    # -> ``elevation.run_detached``). GitHub's Windows runners (and an admin dev prompt) ARE elevated, so without this
    # every test that drives the UAC seams would instead spawn a real elevated child. Pinned to the UAC path;
    # tests/test_elevated_session_direct.py re-points it to the real predicate and mocks ``is_elevated`` + ``Popen``.
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    # DSYNC-119 review F3: an elevated session skips the preamble's user-file housekeeping (legacy migration, orphan
    # sweep). Pinned to "not elevated" so the suite behaves the same on an elevated runner as on a dev prompt.
    monkeypatch.setattr(windows, "skips_profile_housekeeping", lambda: False, raising=False)
    # DSYNC-119 review M1: the parent refuses to start an op while another one holds the named mutex. Pinned to "no op
    # in progress" so a real DistrictSync change running on the developer's machine can never flip a test;
    # tests/test_elevated_direct_review.py re-points it.
    monkeypatch.setattr(elevation, "op_in_progress", lambda: False, raising=False)


@pytest.fixture(autouse=True)
def _no_real_lsa_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """HARD test-safety guard (DSYNC-111): no test reads this computer's real user-rights policy.

    ``batch_right.read_right`` is the post-registration seam over the DSYNC-33 LSA read; without this a headless or
    window registration test would resolve a made-up account against the real directory and read the real policy.
    It answers UNKNOWN (the honest "could not read") unless a test re-points it.
    """
    from src.scheduler import batch_right
    from src.scheduler.schedule_check import RightState

    monkeypatch.setattr(batch_right, "read_right", lambda account: RightState.UNKNOWN)
    # Round 2: the local-account token read (LSA + Net API) behind it, for tests that restore the live chain.
    # ``tests/test_batch_right.py`` asserts this patch lands, so ``raising=False`` cannot hide a rename.
    monkeypatch.setattr(batch_right, "_local_facts", lambda account: None, raising=False)


@pytest.fixture(autouse=True)
def _no_real_updater_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """HARD test-safety guard (plan 0055 U2a): no test resolves the real ``%ProgramData%\\DistrictSync-Updater``.

    The SYSTEM updater's state folder is created by the elevated provisioning op; a test that reaches
    ``ensure_updater_dir`` or the service's log would otherwise touch the real machine folder. Tests that drive the
    folder decision re-point this seam themselves.
    """
    monkeypatch.setattr("src.update.service.state_dir", lambda: tmp_path / "ProgramData" / "DistrictSync-Updater")


@pytest.fixture(autouse=True)
def _no_real_grant_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """HARD test-safety guard (DSYNC-115): no test reads or writes the real ``HKLM\\SOFTWARE\\DistrictSync`` grant record.

    Read as "no record" (an install from before it existed); a write is a test bug and fails loudly rather than
    reaching the registry. ``tests/test_provisioning.py``'s rig replaces both with an in-memory record.
    """

    def _refuse(_sids: list[str]) -> None:
        raise AssertionError("a test tried to write the real grant record")

    monkeypatch.setattr("src.scheduler.provisioning._read_grant_ledger_value", lambda: None)
    monkeypatch.setattr("src.scheduler.provisioning._write_grant_ledger_value", _refuse)


@pytest.fixture
def transformer():
    """Fresh DataTransformer with school year pre-set."""
    t = DataTransformer()
    t.set_school_year(2025, "08-25", "07-25")
    return t


@pytest.fixture
def transformer_bare():
    """DataTransformer with no school year set (for testing determine_school_year)."""
    return DataTransformer()


# ---------------------------------------------------------------------------
# Mapping / config fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def base_mapping():
    """Load the real myedbc mapping file."""
    mapping_path = Path("config/mappings/myedbc_mapping.yaml")
    with open(mapping_path) as f:
        return yaml.safe_load(f)


@pytest.fixture
def global_config(base_mapping):
    """The real mapping's ``global_config`` SECTION — exactly the shape production passes.

    Plan 0053 S9 deleted the nested ``mappings`` this fixture used to inject: production
    never puts ``mappings`` inside the section (``run_transform`` publishes them through
    ``DataTransformer.set_entity_mappings``), so the injection let the tests read a
    config path a real run never had. A test that needs another entity's mapping
    publishes it the production way — ``transformer.set_entity_mappings(...)``.
    """
    return dict(base_mapping.get("global_config", {}))


@pytest.fixture
def published_transformer(base_mapping):
    """A ``DataTransformer`` with the base mapping's entity ``mappings`` PUBLISHED — production's shape.

    ``run_transform`` calls ``set_entity_mappings`` once per run, before any entity, so
    Classes/Enrollments read the Students mapping (``Grade``/``Homeroom``/``User ID``) and
    the Classes ``Grade`` through ``context.entity_mappings``. A bare ``DataTransformer()``
    answers every one of those reads with the resolver DEFAULT — the dead-path shape the
    deleted ``global_config["mappings"]`` injection hid (plan 0053 S9). The mapping
    fixtures (``students_mapping`` …) are the SAME objects published here, as in a run.
    The school year is left to the caller.
    """
    transformer = DataTransformer()
    transformer.set_entity_mappings(base_mapping["mappings"])
    return transformer


@pytest.fixture
def students_mapping(base_mapping):
    return base_mapping["mappings"]["Students"]


@pytest.fixture
def staff_mapping(base_mapping):
    return base_mapping["mappings"]["Staff"]


@pytest.fixture
def family_mapping(base_mapping):
    return base_mapping["mappings"]["Family"]


@pytest.fixture
def classes_mapping(base_mapping):
    return base_mapping["mappings"]["Classes"]


@pytest.fixture
def enrollments_mapping(base_mapping):
    return base_mapping["mappings"]["Enrollments"]


@pytest.fixture
def student_attendance_mapping(base_mapping):
    """SD51-shaped StudentAttendance mapping: BOTH bands declared.

    The base now declares NO `source_files` for StudentAttendance — each
    district selects the band(s) it runs by which roles it declares. This
    fixture starts from the base entity (headers + 28-col field_map) and adds
    both `source_files` roles, so the transformer resolves both bands by role.
    Single-band variants override `source_files` below.

    The BASE's standard headerless `StudentPeriodAbsences.txt` is used here
    deliberately: these are transformer-level tests of the two-band shape, and the
    filename is only a dict key. It is no longer SD51's own spelling — that district
    overrides the 8-12 band to its Enhanced export (DECISIONS 2026-09-12); the
    config-level pins for that live in `test_transform_student_attendance.py`.
    """
    mapping = dict(base_mapping["mappings"]["StudentAttendance"])
    mapping["source_files"] = {
        "daily_absences": "StudentDailyAbsences.txt",
        "period_absences": "StudentPeriodAbsences.txt",
    }
    return mapping


@pytest.fixture
def student_attendance_daily_only_mapping(student_attendance_mapping):
    """StudentAttendance mapping declaring ONLY the K-7 daily band."""
    mapping = dict(student_attendance_mapping)
    mapping["source_files"] = {"daily_absences": "StudentDailyAbsences.txt"}
    return mapping


@pytest.fixture
def student_attendance_period_only_mapping(student_attendance_mapping):
    """StudentAttendance mapping declaring ONLY the 8-12 period band."""
    mapping = dict(student_attendance_mapping)
    mapping["source_files"] = {"period_absences": "StudentPeriodAbsences.txt"}
    return mapping


@pytest.fixture
def attendance_global_config(base_mapping):
    """global_config carrying the real `attendance.daily` derivation block.

    Mirrors how the pipeline passes global_config to the transformer; the
    StudentAttendance transformer reads `global_config.attendance.daily`.
    """
    return dict(base_mapping.get("global_config", {}))


@pytest.fixture
def student_daily_absences_df():
    """Synthetic Student Daily Absences (K-7) — headers already injected/normalized.

    Columns use the normalized (lowercase) names the extractor produces after
    injecting the headerless file's `headers:` list. NO real PII.
    """
    return pd.DataFrame(
        {
            "school number": ["100", "100", "100", "100", "100"],
            "student number": ["S1", "S2", "S3", "S4", "S5"],
            "absence date": ["18-Sep-2024", "18-Sep-2024", "19-Sep-2024", "20-Sep-2024", "20-Sep-2024"],
            "absent code am": ["A", "A", "T", "A", ""],  # last row blank -> dropped
            "authorized am": ["N", "Y", "N", "N", ""],
            "portion absent": [1.0, 0.5, 1.0, 0.25, 0.0],
        }
    )


@pytest.fixture
def student_period_absences_df():
    """Synthetic Student Period Absences (8-12) — headers injected/normalized.

    Per-period PASS-THROUGH band: one output row per row here, category passed
    through as-is. Columns use the normalized (lowercase) names the extractor
    produces after injecting the headerless `StudentPeriodAbsences.txt` headers.
    Includes a non-accepted category (`OffSite`) that must survive, a blank
    category and a blank student-number row (both dropped), and two identical
    rows (no dedup -> two output rows). NO real PII.
    """
    return pd.DataFrame(
        {
            "school number": ["100", "100", "100", "100", "100", "100", "100"],
            "student number": ["P1", "P1", "P2", "P3", "P4", "", "P5"],
            "absence date": [
                "2024-09-18",  # already ISO -> stays 2024-09-18
                "2024-09-18",  # identical to row 0 -> NOT deduped
                "19-Sep-2024",
                "19-Sep-2024",
                "20-Sep-2024",
                "20-Sep-2024",  # blank student number -> dropped
                "20-Sep-2024",  # blank category -> dropped
            ],
            "absence category": ["A", "A", "L", "OffSite", "AD", "A", ""],
        }
    )


# ---------------------------------------------------------------------------
# Synthetic GDE DataFrames
# ---------------------------------------------------------------------------


@pytest.fixture
def student_demographic_df():
    """Synthetic StudentDemographicInformation with various enrollment states."""
    return pd.DataFrame(
        {
            "student number": ["S001", "S002", "S003", "S004", "S005", "S006", "S007"],
            "legal first name": ["Alice", "Bob", "Charlie", "Diana", "Eve", "Frank", "Grace"],
            "legal surname": ["Smith", "Jones", "Brown", "White", "Green", "Black", "Taylor"],
            "date of birth": [
                "2010-01-15",
                "2009-06-20",
                "2011-03-10",
                "2010-11-05",
                "2008-09-22",
                "2012-04-18",
                "2010-07-30",
            ],
            "grade": ["K", "3", "7", "10", "12", "1", "5"],
            "school number": ["100", "100", "100", "200", "200", "100", "100"],
            "homeroom": ["A1", "A1", "B2", "C3", "C4", "A1", "B2"],
            "previous school number": ["", "99", "", "150", "", "", ""],
            "usual first name": ["Ali", "", "Chuck", "", "Evie", "", "Gracie"],
            "usual surname": ["", "", "", "", "", "", ""],
            # Every student carries an email: since plan 0053 S13d a student missing one is left
            # out of Students.csv (a required value) — the dedicated tests plant that case.
            "student email address": [
                "alice@test.ca",
                "bob@test.ca",
                "charlie@test.ca",
                "diana@test.ca",
                "eve@test.ca",
                "frank@test.ca",
                "grace@test.ca",
            ],
            "enrolment status": ["Active", "Active", "Active", "Active", "Active", "Active", "PreReg"],
            "teacher name": ["Ms. Harper", "Ms. Harper", "Mr. Reed", "Mrs. Liu", "Mr. Singh", "Ms. Harper", "Mr. Reed"],
            "teacher id": ["T001", "T001", "T002", "T003", "T004", "T001", "T002"],
        }
    )


@pytest.fixture
def student_demographic_with_withdraw_df():
    """Students with withdraw dates instead of enrollment status."""
    return pd.DataFrame(
        {
            "student number": ["S001", "S002", "S003", "S004", "S005"],
            "legal first name": ["Alice", "Bob", "Charlie", "Diana", "Eve"],
            "legal surname": ["Smith", "Jones", "Brown", "White", "Green"],
            "date of birth": ["2010-01-15", "2009-06-20", "2011-03-10", "2010-11-05", "2008-09-22"],
            "grade": ["5", "8", "10", "12", "3"],
            "school number": ["100", "100", "200", "200", "100"],
            "homeroom": ["A1", "B2", "C3", "C4", "A1"],
            "previous school number": ["", "", "", "", ""],
            "usual first name": ["", "", "", "", ""],
            "usual surname": ["", "", "", "", ""],
            # An email each (a required value since plan 0053 S13d — this fixture tests withdraw dates).
            "student email address": ["a@test.ca", "b@test.ca", "c@test.ca", "d@test.ca", "e@test.ca"],
            "withdraw date": [
                "",  # No date → Active
                "15-Jan-2020",  # Past → Inactive (%d-%b-%Y)
                "2099-12-31",  # Future → Active (%Y-%m-%d)
                "01/01/2020",  # Past → Inactive (%m/%d/%Y)
                "BADDATE",  # Unparseable → Inactive
            ],
            "teacher name": ["Ms. Harper", "Mr. Reed", "Mrs. Liu", "Mr. Singh", "Ms. Harper"],
            "teacher id": ["T001", "T002", "T003", "T004", "T001"],
        }
    )


@pytest.fixture
def student_schedule_df():
    """Synthetic StudentSchedule with mix of homeroom and non-homeroom grades."""
    return pd.DataFrame(
        {
            "student number": ["S001", "S002", "S003", "S004", "S005", "S006", "S007", "S003", "S004"],
            "student id": ["S001", "S002", "S003", "S004", "S005", "S006", "S007", "S003", "S004"],
            "school number": ["100", "100", "100", "200", "200", "100", "100", "100", "200"],
            "school year": [
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
                "2025/2026",
            ],
            "grade": ["K", "3", "7", "10", "12", "1", "5", "7", "10"],
            "master timetable id": ["MT001", "MT002", "MT003", "MT004", "MT005", "MT006", "MT007", "MT008", "MT009"],
            "teacher id": ["T001", "T001", "T002", "T003", "T004", "T001", "T002", "T002", "T003"],
            "section letter": ["A", "A", "B", "A", "A", "A", "B", "A", "B"],
            "district course code": ["HR-K", "HR-3", "SCI07", "MAT10", "ENG12", "HR-1", "HR-5", "ENG07", "SCI10"],
            "primary teacher": ["Y", "Y", "Y", "Y", "Y", "Y", "Y", "Y", "Y"],
            "teacher name": ["Harper", "Harper", "Reed", "Liu", "Singh", "Harper", "Reed", "Reed", "Liu"],
        }
    )


@pytest.fixture
def staff_info_df():
    """Synthetic StaffInformationEnhanced."""
    return pd.DataFrame(
        {
            "teacher id": ["T001", "T002", "T003", "T004", "T005"],
            "first name": ["Jane", "Mark", "Linda", "Raj", "Sara"],
            "last name": ["Harper", "Reed", "Liu", "Singh", "Chen"],
            "email address": [
                "harper@school.ca",
                "reed@school.ca",
                "liu@school.ca",
                "singh@school.ca",
                "chen@school.ca",
            ],
            "teaching staff": ["Y", "Y", "Y", "Y", "N"],
            "school number": ["100", "100", "200", "200", "100"],
        }
    )


@pytest.fixture
def course_info_df():
    """Synthetic CourseInformation."""
    return pd.DataFrame(
        {
            "school number": ["100", "100", "200", "200", "100", "100"],
            "course code": ["SCI07", "ENG07", "MAT10", "ENG12", "SCI10", "HR-K"],
            "title": ["Science 7", "English 7", "Math 10", "English 12", "Science 10", "Homeroom K"],
        }
    )


@pytest.fixture
def emergency_contact_df():
    """Synthetic EmergencyContactInformation."""
    return pd.DataFrame(
        {
            "student number": ["S001", "S001", "S002", "S003", "S004"],
            "first name": ["John", "Mary", "Robert", "Susan", "James"],
            "last name": ["Smith", "Smith", "Jones", "Brown", "White"],
            "email address": ["john@mail.com", "mary@mail.com", "robert@mail.com", "susan@mail.com", "james@mail.com"],
        }
    )


@pytest.fixture
def class_info_enh_df():
    """Synthetic ClassInformationEnh for blended class detection.

    Creates a scenario where teacher T010 teaches two different grade levels
    at the same time slot (term=1, semester=1, day=1, period=1) — this should
    be detected as a blended class.
    """
    return pd.DataFrame(
        {
            "school number": ["300", "300", "300", "300"],
            "teacher id": ["T010", "T010", "T010", "T020"],
            "master timetable id": ["MT100", "MT101", "MT102", "MT103"],
            "course code": ["ENG01", "ENG02", "SCI03", "MAT10"],
            "term": ["1", "1", "1", "1"],
            "semester": ["1", "1", "1", "1"],
            "day": ["1", "1", "1", "2"],
            "period": ["1", "1", "1", "1"],
        }
    )


@pytest.fixture
def blended_schedule_df():
    """Student schedule that matches the blended class_info_enh scenario."""
    return pd.DataFrame(
        {
            "student number": ["S100", "S101", "S102", "S103"],
            "student id": ["S100", "S101", "S102", "S103"],
            "school number": ["300", "300", "300", "300"],
            "school year": ["2025/2026", "2025/2026", "2025/2026", "2025/2026"],
            "grade": ["1", "2", "3", "10"],
            "master timetable id": ["MT100", "MT101", "MT102", "MT103"],
            "teacher id": ["T010", "T010", "T010", "T020"],
            "section letter": ["A", "A", "A", "B"],
            "district course code": ["ENG01", "ENG02", "SCI03", "MAT10"],
            "primary teacher": ["Y", "Y", "Y", "Y"],
            "teacher name": ["Adams", "Adams", "Adams", "Baker"],
        }
    )


@pytest.fixture
def blended_course_info_df():
    """Course info for the blended class scenario."""
    return pd.DataFrame(
        {
            "school number": ["300", "300", "300", "300"],
            "course code": ["ENG01", "ENG02", "SCI03", "MAT10"],
            "title": ["English 1", "English 2", "Science 3", "Math 10"],
        }
    )


@pytest.fixture
def blended_staff_df():
    """Staff info for the blended class scenario."""
    return pd.DataFrame(
        {
            "teacher id": ["T010", "T020"],
            "first name": ["Adam", "Betty"],
            "last name": ["Adams", "Baker"],
            "email address": ["adams@school.ca", "baker@school.ca"],
            "teaching staff": ["Y", "Y"],
            "school number": ["300", "300"],
        }
    )


# ---------------------------------------------------------------------------
# Assembled raw_data dicts (what the extractor would produce)
# ---------------------------------------------------------------------------


@pytest.fixture
def raw_data(student_demographic_df, student_schedule_df, staff_info_df, course_info_df, emergency_contact_df):
    """Standard raw_data dict with all source files loaded."""
    return {
        "StudentDemographicInformation.txt": student_demographic_df,
        "StudentSchedule.txt": student_schedule_df,
        "StaffInformationEnhanced.txt": staff_info_df,
        "CourseInformation.txt": course_info_df,
        "EmergencyContactInformation.txt": emergency_contact_df,
        "ClassInformationEnh.txt": pd.DataFrame(),  # No class info by default
    }


@pytest.fixture
def raw_data_with_blended(
    student_demographic_df,
    blended_schedule_df,
    blended_staff_df,
    blended_course_info_df,
    emergency_contact_df,
    class_info_enh_df,
):
    """Raw data dict set up for blended class detection."""
    return {
        "StudentDemographicInformation.txt": student_demographic_df,
        "StudentSchedule.txt": blended_schedule_df,
        "StaffInformationEnhanced.txt": blended_staff_df,
        "CourseInformation.txt": blended_course_info_df,
        "EmergencyContactInformation.txt": emergency_contact_df,
        "ClassInformationEnh.txt": class_info_enh_df,
    }


# ---------------------------------------------------------------------------
# The frozen SD74 snapshot corpus, as a RE-RUNNABLE transform (plan 0042).
#
# Both grade-scope slices prove their "every other config is byte-identical"
# negative with a DIFFERENTIAL over this corpus — the same inputs run twice,
# once with a scope key injected — so the runner lives here rather than in
# either slice's module: a second copy would be the fourth spelling of one
# idiom, and the two differentials would drift apart silently.
# ---------------------------------------------------------------------------
_SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"


@pytest.fixture(scope="session")
def sd74_frozen_corpus(tmp_path_factory):
    """``(shipped_global_config, run)`` over the frozen SD74 snapshot inputs.

    ``run(**overrides)`` transforms a FRESH copy of the extracted frames under
    the shipped ``global_config`` plus ``overrides``, and returns the
    :class:`~src.etl.pipeline.TransformOutputs`. Uses ``run_transform`` (no file
    writes, no run record, no anomaly check), so nothing outside the process is
    touched and the runs cannot influence each other.

    Session-scoped because extraction is the expensive part and every consumer
    is read-only; the per-run ``.copy()`` is what makes that safe.
    """
    from unittest.mock import patch

    from src.config.loader import load_config
    from src.etl.extractor import DataExtractor
    from src.etl.outcomes import OutcomeLedger
    from src.etl.pipeline import configured_entity_order, extract_required_files, run_transform

    empty_user_dir = tmp_path_factory.mktemp("sd74_frozen_empty_user_mappings")
    with (
        patch("src.config.loader.bundle_mappings_dir", return_value=_SNAPSHOT_DIR / "config"),
        patch("src.config.loader.user_mappings_dir", return_value=empty_user_dir),
    ):
        config = load_config("sd74myedbc")

    raw = config.to_raw_dict()
    mappings = raw["mappings"]
    file_headers: dict[str, list[str]] = {}
    for entity_cfg in mappings.values():
        for filename, header_list in entity_cfg.get("headers", {}).items():
            file_headers[filename] = header_list
    extracted = DataExtractor(str(_SNAPSHOT_DIR / "input")).load_data(
        extract_required_files(config), file_headers=file_headers
    )

    def run(**overrides):
        global_config = {**raw["global_config"], **overrides}
        return run_transform(
            {name: frame.copy() for name, frame in extracted.items()},
            mappings,
            global_config,
            ledger=OutcomeLedger(configured_entity_order(mappings, global_config)),
        )

    return raw["global_config"], run


@pytest.fixture
def eligible(monkeypatch, tmp_path):
    """An installed build under a Velopack install, per-user profile, update-ready (plan 0054 S4/S5 tests).

    Stamps the installed flavour, lays out ``<root>/Update.exe`` + ``<root>/current/DistrictSync.exe`` and points
    ``sys.executable`` at it, and pins the scope/override/version guards open. Returns ``state`` (the updater state dir)
    and ``config`` (a default ``AppConfig``).
    """
    from types import SimpleNamespace

    from src.config.app_config import AppConfig
    from src.update import check, health
    from tests.test_installed_flavour import _install_layout, _stamp

    _stamp(monkeypatch, "installed")
    monkeypatch.setattr("sys.executable", _install_layout(tmp_path))
    monkeypatch.setattr(check.paths, "is_machine_scope", lambda: False)
    monkeypatch.setattr(check.paths, "data_dir_override_active", lambda: False)
    monkeypatch.setattr(check, "app_version", lambda: "3.30.0")
    monkeypatch.setattr(health, "app_version", lambda: "3.30.0")
    # Plan 0055 U1: no registry values, and the default pinned to "on" so these tests keep exercising the full
    # download-stage-apply check they were written for. Notify (the real default) and off: tests/test_update_mode.py.
    from src.update import policy

    monkeypatch.setattr(policy, "_read_hklm_string", lambda key_path, name: None)
    monkeypatch.setattr(policy, "DEFAULT_UPDATE_MODE", policy.ON)
    return SimpleNamespace(state=tmp_path / "state", config=AppConfig())
