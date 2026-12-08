"""DSYNC-119: an ALREADY-ELEVATED session runs every elevated op directly; an unsealable request says what to do.

Measured on Server 2022 Core over WinRM (a domain administrator's remote PowerShell session, the normal way to manage
Server Core): the session is already elevated, ``ShellExecute runas`` works, but DPAPI CurrentUser ``Protect`` fails —
a network logon has no credentials to unlock the user's master key. The DPAPI seal of the elevation request was the
failure, not UAC. SSH sessions are the same logon class.

So there is ONE seam, :func:`src.scheduler.windows.run_elevated_op`, that decides "direct vs UAC child":

* elevated → the op runs IN THIS PROCESS through the SAME dispatch the elevated child runs
  (``elevated_apply.run_in_process``): no DPAPI, no handshake file, no ShellExecute;
* not elevated → the UAC child path, unchanged;
* not elevated and the seal fails → ``ElevationResult.SEAL_UNAVAILABLE``, which every caller maps to its OWN
  outcome carrying the "run it from an elevated shell" advice — never the generic "could not start".

Nothing here elevates, touches a real ACL, the registry or ProgramData: ``is_elevated``, DPAPI and ShellExecute are
mocked, and every op's engine function is replaced.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import threading
from pathlib import Path

import pytest

from src.scheduler import elevated_apply, elevation, migration_apply, provision_session, windows
from src.scheduler.elevation import ElevationOutcome, ElevationResult
from src.scheduler.provision_session import GrantOutcome, ProvisionOutcome
from src.scheduler.task_com import PrincipalKind

_SECRET = "Hunter2-DSYNC119-not-a-real-password"
_SRC = Path(__file__).resolve().parents[1] / "src"

# Captured at import, BEFORE conftest's autouse guard re-points it for every test.
_REAL_RUNS_DIRECTLY = windows.runs_ops_directly


class _Calls:
    """Records every forbidden-on-the-direct-path call (DPAPI seal, the handshake file, ShellExecute)."""

    def __init__(self) -> None:
        self.protect: list[bytes] = []
        self.shell: list[tuple[str, str]] = []
        self.child: list[tuple[Path, Path]] = []


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> _Calls:
    rec = _Calls()

    def protect(data: bytes) -> bytes:
        rec.protect.append(data)
        return b"sealed:" + data

    def shell(file: str, params: str) -> tuple[int, int]:
        rec.shell.append((file, params))
        return (0, 1223)

    monkeypatch.setattr(elevation, "protect_blob", protect)
    monkeypatch.setattr(elevation, "_set_owner_only_dacl", lambda path: None)
    monkeypatch.setattr(elevation, "_shell_execute_runas", shell)
    return rec


@pytest.fixture
def elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    """The parent is already elevated (WinRM / SSH as an administrator, or an elevated prompt)."""
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: True)


@pytest.fixture
def not_elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: False)


@pytest.fixture
def seal_fails(monkeypatch: pytest.MonkeyPatch, calls: _Calls) -> None:
    """DPAPI CurrentUser Protect fails exactly as measured over WinRM (a network logon has no master key)."""

    def protect(data: bytes) -> bytes:
        calls.protect.append(data)
        raise OSError("CryptProtectData failed (Windows error -2146893813).")

    monkeypatch.setattr(elevation, "protect_blob", protect)


def _child_writes(
    monkeypatch: pytest.MonkeyPatch, calls: _Calls, result: dict | None, outcome=ElevationResult.COMPLETED
):
    """The UAC child seam: writes ``result`` to the result file and reports ``outcome``."""

    def run(req_path: Path, res_path: Path, **_kw) -> ElevationOutcome:
        calls.child.append((req_path, res_path))
        if result is not None:
            res_path.write_text(json.dumps(result), encoding="utf-8")
        return ElevationOutcome(outcome, exit_code=0 if outcome is ElevationResult.COMPLETED else None)

    monkeypatch.setattr(windows, "run_elevated_child", run)


def _dispatch_answers(monkeypatch: pytest.MonkeyPatch, result: dict) -> list[dict]:
    """Replace the in-process dispatch with one answering ``result``; returns the payloads it saw."""
    seen: list[dict] = []

    def run(payload: dict) -> dict:
        seen.append(payload)
        return dict(result)

    monkeypatch.setattr(elevated_apply, "run_in_process", run)
    return seen


# --------------------------------------------------------------------------- #
# 1. Elevated -> direct: no DPAPI, no handshake, no ShellExecute               #
# --------------------------------------------------------------------------- #


class TestElevatedRunsDirectly:
    def test_the_seam_dispatches_in_process_and_never_seals_or_prompts(self, monkeypatch, calls, elevated):
        seen = _dispatch_answers(monkeypatch, {"ok": True, "message": ""})
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.COMPLETED
        assert run.result == {"ok": True, "message": ""}
        assert run.direct is True
        assert seen == [{"op": "grant_current_user"}]
        assert calls.protect == [] and calls.shell == [] and calls.child == []

    def test_no_handshake_file_is_written(self, monkeypatch, calls, elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
        _dispatch_answers(monkeypatch, {"ok": True, "message": ""})
        windows.run_elevated_op({"op": "grant_current_user"})
        assert not (tmp_path / "hs").exists()

    def test_machine_setup_over_winrm_provisions_without_dpapi(self, monkeypatch, calls, elevated):
        """The lab bug itself: elevated session, DPAPI would fail; the setup must not even try it."""
        monkeypatch.setattr(
            provision_session, "build_machine_setup_payload", lambda **kw: {"op": "machine_setup", "user": ""}
        )

        def protect(data: bytes) -> bytes:
            raise AssertionError("DPAPI must not be called in an elevated session")

        monkeypatch.setattr(elevation, "protect_blob", protect)
        _dispatch_answers(monkeypatch, {"ok": True, "message": ""})
        attempt = provision_session.request_machine_setup(
            update_mode="notify", sftp=False, sftp_host="", sftp_username=""
        )
        assert attempt.outcome is ProvisionOutcome.PROVISIONED
        assert calls.shell == []

    def test_request_access_is_granted_directly(self, monkeypatch, calls, elevated):
        _dispatch_answers(monkeypatch, {"ok": True, "message": ""})
        assert provision_session.request_access() is GrantOutcome.GRANTED
        assert calls.protect == [] and calls.shell == []

    def test_the_payload_round_trips_through_json_like_the_child_sees_it(self, monkeypatch, calls, elevated):
        """The in-process op sees what the child would: JSON types, not the caller's own objects."""
        seen: list[dict] = []

        def dispatch(payload: dict, sink: object) -> None:
            seen.append(payload)
            elevated_apply._write_result(sink, True)

        monkeypatch.setattr(elevated_apply, "_dispatch", dispatch)
        original = {"op": "set_update_mode", "update_mode": "notify", "nested": ("a", "b")}
        windows.run_elevated_op(original)
        assert seen[0] == {"op": "set_update_mode", "update_mode": "notify", "nested": ["a", "b"]}
        assert seen[0] is not original


# --------------------------------------------------------------------------- #
# 2. Every op goes through the seam                                            #
# --------------------------------------------------------------------------- #


def _dispatched_ops() -> set[str]:
    """Every ``op == "<literal>"`` the elevated child dispatches on (an AST read of elevated_apply)."""
    tree = ast.parse(Path(elevated_apply.__file__).read_text(encoding="utf-8"))
    ops: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "op"
            and len(node.comparators) == 1
            and isinstance(node.comparators[0], ast.Constant)
            and isinstance(node.comparators[0].value, str)
        ):
            ops.add(node.comparators[0].value)
    return ops


#: op -> the engine attribute the in-process dispatch reaches (replaced, so nothing real runs).
_OP_ENGINE: dict[str, tuple[str, str]] = {
    "register": ("src.scheduler.elevated_apply", "_do_register"),
    "delete": ("src.scheduler.elevated_apply", "_do_delete"),
    "provision": ("src.scheduler.elevated_apply", "_do_provision"),
    "machine_setup": ("src.scheduler.elevated_apply", "_do_machine_setup"),
    "set_update_mode": ("src.scheduler.elevated_apply", "_do_set_update_mode"),
    "grant_current_user": ("src.scheduler.elevated_apply", "_do_grant_current_user"),
    "prune_principal": ("src.scheduler.elevated_apply", "_do_prune_principal"),
    "migrate_nightly": ("src.scheduler.migration_move", "run_in_child"),
}


def test_the_op_table_covers_every_op_the_child_dispatches():
    """Not vacuous, and not stale: a new op without a row here is red."""
    assert len(_dispatched_ops()) >= 8
    assert _dispatched_ops() == set(_OP_ENGINE)


@pytest.mark.parametrize("op", sorted(_OP_ENGINE))
def test_every_op_runs_in_process_through_the_real_dispatch_when_elevated(op, monkeypatch, calls, elevated):
    import importlib

    module_name, attr = _OP_ENGINE[op]
    reached: list[dict] = []

    if op == "migrate_nightly":
        from src.scheduler import migration_move

        class _Moved:
            stage = migration_move.MoveStage.MOVED
            access_kept = False

            @staticmethod
            def wire() -> None:
                return None

        def engine(payload):
            reached.append(payload)
            return _Moved()
    else:

        def engine(payload):
            reached.append(payload)

    monkeypatch.setattr(importlib.import_module(module_name), attr, engine)
    monkeypatch.setattr(elevated_apply, "_schedule_check", lambda payload: None)
    monkeypatch.setattr(elevated_apply, "_batch_right", lambda payload: None)

    run = windows.run_elevated_op({"op": op, "marker": op})
    assert reached == [{"op": op, "marker": op}]
    assert run.direct is True and run.outcome.result is ElevationResult.COMPLETED
    assert run.result is not None and run.result["ok"] is True
    assert calls.protect == [] and calls.shell == [] and calls.child == []


def _calls_named(name: str) -> list[str]:
    """``path:function`` for every call to ``<anything>.name(...)`` or ``name(...)`` under src/."""
    found: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(func):
                if isinstance(node, ast.Call):
                    callee = node.func
                    called = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
                    if called == name:
                        found.append(f"{path.relative_to(_SRC).as_posix()}:{func.name}")
    return found


def test_only_the_seam_seals_a_request_or_launches_the_child():
    """The ONE place that decides direct vs UAC: no caller may seal or launch on its own any more."""
    assert set(_calls_named("write_request")) == {"scheduler/windows.py:run_elevated_op"}
    assert set(_calls_named("run_elevated_child")) == {"scheduler/windows.py:run_elevated_op"}
    assert set(_calls_named("read_result")) == {"scheduler/windows.py:run_elevated_op"}


def test_every_parent_side_caller_uses_the_seam():
    callers = {c.split(":")[1] for c in _calls_named("run_elevated_op")}
    assert {
        "_register_elevated",
        "delete_task_elevated",
        "_elevate_and_read",
        "request_access",
        "request_removal_with_revoke",
        "_elevate",
    } <= callers


# --------------------------------------------------------------------------- #
# 3. Not elevated -> the UAC child path, unchanged                             #
# --------------------------------------------------------------------------- #


class TestNotElevatedKeepsTheUacChild:
    def test_the_request_is_sealed_and_the_child_launched(self, monkeypatch, calls, not_elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
        _child_writes(monkeypatch, calls, {"ok": True, "message": ""})
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.direct is False
        assert run.outcome.result is ElevationResult.COMPLETED
        assert run.result == {"ok": True, "message": ""}
        assert len(calls.protect) == 1 and len(calls.child) == 1
        # The handshake files are cleaned up by the seam.
        assert list((tmp_path / "hs").glob("*")) == []

    def test_the_migration_budget_still_reaches_the_child(self, monkeypatch, calls, not_elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
        budgets: list[object] = []

        def run(req_path, res_path, *, timeout_s=None):
            budgets.append(timeout_s)
            return ElevationOutcome(ElevationResult.DECLINED)

        monkeypatch.setattr(windows, "run_elevated_child", run)
        windows.run_elevated_op({"op": "migrate_nightly"}, timeout_s=123.0)
        assert budgets == [123.0]

    def test_request_access_still_goes_through_uac(self, monkeypatch, calls, not_elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
        _child_writes(monkeypatch, calls, {"ok": True, "message": ""})
        assert provision_session.request_access() is GrantOutcome.GRANTED
        assert len(calls.child) == 1


# --------------------------------------------------------------------------- #
# 4. Not elevated + the DPAPI seal fails -> the clear refusal                 #
# --------------------------------------------------------------------------- #


_ADVICE = elevation.ELEVATED_SHELL_ADVICE


def test_the_advice_names_the_elevated_shell_and_remote_sessions():
    assert "elevated (administrator) PowerShell or command prompt" in _ADVICE
    assert "remote PowerShell or SSH" in _ADVICE
    assert "DistrictSync.exe" in _ADVICE


class TestSealFailureRefusesWithAdvice:
    @pytest.fixture(autouse=True)
    def _hs(self, monkeypatch, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")

    def test_the_seam_reports_its_own_outcome_and_never_prompts(self, monkeypatch, calls, not_elevated, seal_fails):
        _child_writes(monkeypatch, calls, {"ok": True})
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.SEAL_UNAVAILABLE
        assert run.result is None and calls.child == [] and calls.shell == []

    def test_write_request_raises_the_typed_seal_error(self, calls, seal_fails):
        with pytest.raises(elevation.SealUnavailable):
            elevation.write_request({"op": "grant_current_user"})

    def test_the_typed_seal_error_is_still_an_oserror(self):
        """Any caller still catching OSError keeps catching it (never a traceback)."""
        assert issubclass(elevation.SealUnavailable, OSError)

    def test_machine_setup_has_its_own_outcome(self, monkeypatch, calls, not_elevated, seal_fails):
        monkeypatch.setattr(
            provision_session, "build_machine_setup_payload", lambda **kw: {"op": "machine_setup", "user": ""}
        )
        attempt = provision_session.request_machine_setup(
            update_mode="notify", sftp=False, sftp_host="", sftp_username=""
        )
        assert attempt.outcome is ProvisionOutcome.NEEDS_ELEVATED_SHELL

    def test_machine_setup_cli_says_what_to_do_and_exits_1(self, monkeypatch, calls, not_elevated, seal_fails):
        from src.scheduler import machine_setup
        from src.scheduler.provision_session import HandoverOutcome

        monkeypatch.setattr(machine_setup, "delivery_seed", lambda: (False, "", ""))
        monkeypatch.setattr("src.scheduler.task_com.runs_from_per_user_install", lambda exe: False)
        monkeypatch.setattr(provision_session, "switch_state", lambda: False)
        monkeypatch.setattr(
            provision_session, "build_machine_setup_payload", lambda **kw: {"op": "machine_setup", "user": ""}
        )
        monkeypatch.setattr(provision_session, "complete_handover", lambda **kw: HandoverOutcome(handed_over=False))
        result = machine_setup.run("notify")
        assert result.code == 1
        text = "\n".join(result.lines)
        assert _ADVICE in text
        assert machine_setup.MACHINE_SETUP_COPY["unavailable"] not in text
        assert "needs_elevated_shell" in machine_setup.MACHINE_SETUP_NOT_RUN

    def test_request_access_has_its_own_outcome(self, monkeypatch, calls, not_elevated, seal_fails):
        assert provision_session.request_access() is GrantOutcome.NEEDS_ELEVATED_SHELL

    def test_update_mode_has_its_own_outcome(self, monkeypatch, calls, not_elevated, seal_fails):
        attempt = provision_session.request_update_mode("notify")
        assert attempt.outcome is ProvisionOutcome.NEEDS_ELEVATED_SHELL

    def test_update_setting_copy_carries_the_advice(self):
        from src.update import setting

        changed, sentence = setting.apply_message(ProvisionOutcome.NEEDS_ELEVATED_SHELL.value)
        assert changed is False and _ADVICE in sentence

    def test_elevated_register_fails_with_the_advice(self, monkeypatch, calls, not_elevated, seal_fails):
        monkeypatch.setattr("src.scheduler.windows.sys.platform", "win32")
        ok, msg = windows.register_task(
            task_name="DistrictSync_Daily",
            exe_path=Path("C:/DistrictSync/DistrictSync.exe"),
            sis_type="myedbc",
            input_dir=Path("C:/input"),
            output_dir=Path("C:/output"),
            run_time="03:00",
            principal=windows.Principal(kind=PrincipalKind.PASSWORD, user="CORP\\jane", password=_SECRET),
            wake_to_run=True,
        )
        assert ok is False and msg == windows._MSG_ELEVATED_SHELL_REQUIRED
        assert _ADVICE in msg

    def test_elevated_delete_fails_with_the_advice(self, monkeypatch, calls, not_elevated, seal_fails):
        ok, msg = windows.delete_task_elevated("DistrictSync_Daily")
        assert (ok, msg) == (False, windows._MSG_ELEVATED_SHELL_REQUIRED)

    def test_removal_with_revoke_fails_with_the_advice(self, monkeypatch, calls, not_elevated, seal_fails):
        attempt = provision_session.request_removal_with_revoke(
            "DistrictSync_Daily", user="CORP\\svc", kind=PrincipalKind.PASSWORD
        )
        assert attempt.ok is False and attempt.message == windows._MSG_ELEVATED_SHELL_REQUIRED
        assert attempt.revoke is provision_session.RevokeOutcome.NOT_REVOKED

    def test_migration_is_not_run_with_its_own_reason(self, monkeypatch, calls, not_elevated, seal_fails):
        answer = migration_apply._elevate({"op": "migrate_nightly"})
        assert answer.kind is migration_apply.AnswerKind.NOT_RUN
        assert answer.reason == "needs_elevated_shell"
        assert _ADVICE in migration_apply.NOT_RUN_REASONS["needs_elevated_shell"] or (
            "elevated" in migration_apply.NOT_RUN_REASONS["needs_elevated_shell"]
        )

    def test_setup_error_classifier_shows_the_advice(self):
        from src.ui_flet.setup_errors import classify_schedule_error

        out = classify_schedule_error(
            windows._MSG_ELEVATED_SHELL_REQUIRED, False, account_is_current=True, kind=PrincipalKind.PASSWORD
        )
        assert _ADVICE in out

    def test_the_window_maps_the_provision_outcome_to_the_canonical(self):
        from src.ui_flet.screens import setup

        assert (
            setup._PROVISION_OUTCOME_CANONICAL[ProvisionOutcome.NEEDS_ELEVATED_SHELL]
            == windows._MSG_ELEVATED_SHELL_REQUIRED
        )

    def test_the_grant_window_has_copy_for_it(self):
        from src.ui_flet import grant_access

        copy = grant_access.failure_copy(GrantOutcome.NEEDS_ELEVATED_SHELL)
        assert _ADVICE in copy.detail

    def test_a_non_seal_handshake_failure_is_still_the_generic_unavailable(self, monkeypatch, calls, not_elevated):
        """Only the SEAL gets the elevated-shell advice; a broken profile dir stays 'unavailable'."""

        def broken():
            raise RuntimeError("unusable dir")

        monkeypatch.setattr("src.utils.paths.handshake_dir", broken)
        assert provision_session.request_access() is GrantOutcome.UNAVAILABLE


def test_headless_register_says_what_to_do(monkeypatch):
    """``--schedule-register`` on a provision path: the refusal line carries the advice, not an enum value."""
    from src.scheduler import headless

    line = headless.provision_failure_line(
        provision_session.ProvisionAttempt(outcome=ProvisionOutcome.NEEDS_ELEVATED_SHELL)
    )
    assert _ADVICE in line
    assert "needs_elevated_shell" not in line


# --------------------------------------------------------------------------- #
# 5. The outcome mapping is identical on both paths                            #
# --------------------------------------------------------------------------- #


def _machine_setup(monkeypatch) -> provision_session.ProvisionAttempt:
    monkeypatch.setattr(
        provision_session, "build_machine_setup_payload", lambda **kw: {"op": "machine_setup", "user": ""}
    )
    return provision_session.request_machine_setup(update_mode="notify", sftp=False, sftp_host="", sftp_username="")


_RESULTS = {
    "success": {"ok": True, "message": ""},
    "refusal": {"ok": False, "message": "The shared folder could not be created. (step: create_root)"},
    "failure": {"ok": False, "message": "The elevated request was not valid."},
}


@pytest.mark.parametrize("name", sorted(_RESULTS))
def test_provision_mapping_is_identical_direct_and_via_uac(name, monkeypatch, calls, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, _RESULTS[name])
    via_uac = _machine_setup(monkeypatch)

    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    _dispatch_answers(monkeypatch, _RESULTS[name])
    direct = _machine_setup(monkeypatch)
    assert direct == via_uac


@pytest.mark.parametrize("name", sorted(_RESULTS))
def test_grant_mapping_is_identical_direct_and_via_uac(name, monkeypatch, calls, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, _RESULTS[name])
    via_uac = provision_session.request_access()

    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    _dispatch_answers(monkeypatch, _RESULTS[name])
    assert provision_session.request_access() is via_uac


def test_timeout_maps_identically_direct_and_via_uac(monkeypatch, calls, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, None, outcome=ElevationResult.TIMEOUT)
    via_uac = _machine_setup(monkeypatch)
    assert via_uac.outcome is ProvisionOutcome.UNCONFIRMED

    release = threading.Event()
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    monkeypatch.setattr(windows, "_ELEV_TIMEOUT_S", 0.05)

    def slow(payload: dict) -> dict:
        release.wait(5)
        return {"ok": True, "message": ""}

    monkeypatch.setattr(elevated_apply, "run_in_process", slow)
    try:
        run = windows.run_elevated_op({"op": "machine_setup"})
        assert run.outcome.result is ElevationResult.TIMEOUT and run.result is None
        assert _machine_setup(monkeypatch) == via_uac
    finally:
        release.set()


def test_the_direct_floor_is_the_childs_floor(monkeypatch):
    """An op raising something unexpected in-process returns the SAME floor result the child writes."""

    def boom(payload: dict) -> None:
        raise KeyError("surprise")

    monkeypatch.setattr(elevated_apply, "_do_grant_current_user", boom)
    assert elevated_apply.run_in_process({"op": "grant_current_user"}) == {
        "ok": False,
        "message": elevated_apply._MSG_CHILD_FLOOR,
    }


def test_the_direct_refusals_match_the_childs(monkeypatch):
    assert elevated_apply.run_in_process({"op": "no-such-op"}) == {
        "ok": False,
        "message": elevated_apply._MSG_REQUEST_UNREADABLE,
    }
    assert elevated_apply.run_in_process(["not", "a", "dict"]) == {  # type: ignore[arg-type]
        "ok": False,
        "message": elevated_apply._MSG_REQUEST_UNREADABLE,
    }
    assert elevated_apply.run_in_process({"op": "set_update_mode", "extra": 1}) == {
        "ok": False,
        "message": elevated_apply._MSG_REQUEST_INVALID,
    }


# --------------------------------------------------------------------------- #
# 6. The password stays out of argv, env and logs on the direct path          #
# --------------------------------------------------------------------------- #


def test_the_password_stays_in_memory_on_the_direct_path(monkeypatch, calls, elevated, caplog, tmp_path):
    import subprocess

    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    spawned: list[object] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: spawned.append((a, k)))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: spawned.append((a, k)))
    received: list[object] = []
    monkeypatch.setattr(
        "src.scheduler.task_com.register_task_definition", lambda params: received.append(params.password)
    )
    monkeypatch.setattr(windows, "read_schedule", lambda name: windows.ScheduleReadback(found=True))
    monkeypatch.setattr(windows, "current_run_as_user", lambda: "CORP\\admin")
    env_before = dict(os.environ)

    caplog.set_level(logging.DEBUG)
    ok, _msg = windows._register_elevated(
        task_name="DistrictSync_Daily",
        user="CORP\\jane",
        kind=PrincipalKind.PASSWORD,
        run_time="03:00",
        exe_path=Path("C:/Program Files/DistrictSync/DistrictSync.exe"),
        arguments="--sis myedbc --source scheduled",
        working_dir=Path("C:/Program Files/DistrictSync"),
        run_as_password=_SECRET,
        run_highest=True,
        wake_to_run=False,
    )
    assert ok is True
    assert received == [_SECRET]  # it reached the in-process registration, in memory
    assert spawned == [] and calls.shell == [] and calls.protect == []
    assert _SECRET not in caplog.text
    assert dict(os.environ) == env_before and all(_SECRET not in v for v in os.environ.values())
    assert not (tmp_path / "hs").exists()
