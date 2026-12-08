"""DSYNC-119: an ALREADY-ELEVATED session runs every elevated op in a DETACHED child, with no seal and no prompt.

Measured on Server 2022 Core over WinRM (a domain administrator's remote PowerShell session, the normal way to manage
Server Core): the session is already elevated, ``ShellExecute runas`` works, but DPAPI CurrentUser ``Protect`` fails —
a network logon has no credentials to unlock the user's master key. The DPAPI seal of the elevation request was the
failure, not UAC. SSH sessions are the same logon class.

The first cut ran the op IN PROCESS on a daemon thread; the review refuted it (a dropped session, Ctrl+C or a closed
window killed the op halfway: a nightly deleted and not re-registered, a half-committed provision). The owner's
decision: the op stays in a SEPARATE CHILD PROCESS even when already elevated. So there is ONE seam,
:func:`src.scheduler.windows.run_elevated_op`, that decides "direct child vs UAC child":

* elevated → ``elevation.run_detached``: the SAME ``--elevated-apply`` entry point, started by ``CreateProcess`` (a list
  argv, no shell, NO ShellExecute), DETACHED from the console and the process group and broken away from the job; the
  payload goes over an inherited anonymous pipe on the child's stdin (never argv, never env, never a file, no DPAPI);
  the sanitized result comes back as ONE JSON line on the child's stdout; a timeout leaves the child to FINISH;
* not elevated → the UAC child path, unchanged;
* not elevated and the seal fails with the network-logon error class → ``ElevationResult.SEAL_UNAVAILABLE``, which
  every caller maps to its OWN outcome carrying the "run it from an elevated shell" advice. Any other DPAPI error stays
  the generic "could not start".

Nothing here elevates, touches a real ACL, the registry or ProgramData: ``is_elevated``, DPAPI, ShellExecute and
``subprocess.Popen`` are mocked, and every op's engine function is replaced. The ONE real spawn (Windows-only, at the
bottom) sends an op the child refuses before it touches anything.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.scheduler import elevated_apply, elevation, migration_apply, provision_session, provisioning, windows
from src.scheduler.elevation import ElevationOutcome, ElevationResult
from src.scheduler.provision_session import GrantOutcome, ProvisionOutcome
from src.scheduler.task_com import PrincipalKind
from src.utils.dpapi import DpapiError

_SECRET = "Hunter2-DSYNC119-not-a-real-password"
_SRC = Path(__file__).resolve().parents[1] / "src"
_ROOT = _SRC.parent

# Captured at import, BEFORE conftest's autouse guard re-points it for every test.
_REAL_RUNS_DIRECTLY = windows.runs_ops_directly
_REAL_SKIPS_HOUSEKEEPING = getattr(windows, "skips_profile_housekeeping", None)

_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
_CREATE_NO_WINDOW = 0x08000000
_SEC_E_DELEGATION_REQUIRED = 0x80090345  # the measured "must be trusted for delegation"
_NTE_BAD_KEY_STATE = 0x8009000B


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


class _Spawn:
    """A fake ``subprocess.Popen``: records every launch, answers ``answer`` on stdout, or times out."""

    def __init__(self) -> None:
        self.launches: list[dict[str, object]] = []
        self.answer: bytes = b'{"ok": true, "message": ""}\n'
        self.times_out = False
        self.refuse_breakaway = False
        self.launch_error: OSError | None = None
        self.terminated = 0
        self.killed = 0

    def popen(self, argv, **kwargs):  # noqa: ANN001, ANN003, ANN201 - the Popen signature
        spawn = self
        flags = int(kwargs.get("creationflags", 0))
        if spawn.launch_error is not None:
            raise spawn.launch_error
        if spawn.refuse_breakaway and flags & _CREATE_BREAKAWAY_FROM_JOB:
            raise _AccessDenied("CreateProcess: access denied (the job forbids breakaway)")
        record: dict[str, object] = {"argv": argv, "kwargs": kwargs, "input": None, "timeout": None}
        spawn.launches.append(record)

        class _Child:
            returncode = 0
            pid = 4242

            def communicate(self, input=None, timeout=None):  # noqa: A002, ANN001, ANN201
                record["input"] = input
                record["timeout"] = timeout
                if spawn.times_out:
                    raise subprocess.TimeoutExpired(argv, timeout)
                return spawn.answer, b""

            def terminate(self) -> None:
                spawn.terminated += 1

            def kill(self) -> None:
                spawn.killed += 1

            def wait(self, timeout=None):  # noqa: ANN001, ANN201
                return 0

        return _Child()


class _AccessDenied(OSError):
    winerror = 5


@pytest.fixture
def spawn(monkeypatch: pytest.MonkeyPatch) -> _Spawn:
    rec = _Spawn()
    monkeypatch.setattr(elevation.subprocess, "Popen", rec.popen)
    monkeypatch.setattr("src.scheduler.elevation.sys.platform", "win32")
    return rec


@pytest.fixture
def elevated(monkeypatch: pytest.MonkeyPatch, spawn: _Spawn) -> _Spawn:
    """The parent is already elevated (WinRM / SSH as an administrator, or an elevated prompt)."""
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: True)
    return spawn


@pytest.fixture
def not_elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: False)


@pytest.fixture
def seal_fails(monkeypatch: pytest.MonkeyPatch, calls: _Calls) -> None:
    """DPAPI CurrentUser Protect fails exactly as measured over WinRM ("must be trusted for delegation")."""

    def protect(data: bytes) -> bytes:
        calls.protect.append(data)
        raise DpapiError("CryptProtectData", _SEC_E_DELEGATION_REQUIRED)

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


def _flags(launch: dict[str, object]) -> int:
    return int(launch["kwargs"]["creationflags"])  # type: ignore[index]


# --------------------------------------------------------------------------- #
# 1. Elevated -> a direct, detached child: no DPAPI, no handshake, no prompt   #
# --------------------------------------------------------------------------- #


class TestElevatedSpawnsADetachedChild:
    def test_the_seam_spawns_the_same_child_entry_with_a_list_argv(self, calls, elevated):
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.COMPLETED and run.direct is True
        assert run.result == {"ok": True, "message": ""}
        assert len(elevated.launches) == 1
        launch = elevated.launches[0]
        argv = launch["argv"]
        assert isinstance(argv, list) and argv[0] == sys.executable
        assert argv[-2:] == ["--elevated-apply", elevated_apply.STDIN_REQUEST]
        kwargs = launch["kwargs"]
        assert kwargs.get("shell", False) is False  # type: ignore[union-attr]
        assert calls.protect == [] and calls.shell == [] and calls.child == []

    def test_the_child_is_detached_from_the_console_group_and_job(self, calls, elevated):
        windows.run_elevated_op({"op": "grant_current_user"})
        flags = _flags(elevated.launches[0])
        assert flags & _DETACHED_PROCESS
        assert flags & _CREATE_NEW_PROCESS_GROUP
        assert flags & _CREATE_BREAKAWAY_FROM_JOB
        assert not flags & _CREATE_NO_WINDOW  # ignored with DETACHED_PROCESS; never both

    def test_stdin_and_stdout_are_pipes_and_stderr_is_discarded(self, calls, elevated):
        windows.run_elevated_op({"op": "grant_current_user"})
        kwargs = elevated.launches[0]["kwargs"]
        assert kwargs["stdin"] is subprocess.PIPE  # type: ignore[index]
        assert kwargs["stdout"] is subprocess.PIPE  # type: ignore[index]
        assert kwargs["stderr"] is subprocess.DEVNULL  # type: ignore[index]

    def test_the_payload_goes_over_stdin_as_json(self, calls, elevated):
        windows.run_elevated_op({"op": "set_update_mode", "update_mode": "notify"})
        sent = elevated.launches[0]["input"]
        assert isinstance(sent, bytes)
        assert json.loads(sent.decode("utf-8")) == {"op": "set_update_mode", "update_mode": "notify"}

    def test_no_handshake_file_is_written(self, monkeypatch, calls, elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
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
        attempt = provision_session.request_machine_setup(
            update_mode="notify", sftp=False, sftp_host="", sftp_username=""
        )
        assert attempt.outcome is ProvisionOutcome.PROVISIONED
        assert calls.shell == [] and len(elevated.launches) == 1

    def test_request_access_is_granted_through_the_direct_child(self, calls, elevated):
        assert provision_session.request_access() is GrantOutcome.GRANTED
        assert calls.protect == [] and calls.shell == [] and len(elevated.launches) == 1

    def test_the_in_process_path_is_gone(self):
        """The refuted design: no in-process dispatch, no daemon-thread worker in the seam."""
        assert not hasattr(elevated_apply, "run_in_process")
        tree = ast.parse(Path(windows.__file__).read_text(encoding="utf-8"))
        seam = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run_elevated_op")
        called = {
            (c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", ""))
            for c in ast.walk(seam)
            if isinstance(c, ast.Call)
        }
        assert "bounded" not in called and "run_in_process" not in called
        assert "run_detached" in called  # positive twin: the seam reaches the detached child


class TestTheJobBreakaway:
    def test_a_job_that_forbids_breakaway_runs_the_child_in_the_job_and_warns(self, calls, elevated, caplog):
        elevated.refuse_breakaway = True
        caplog.set_level(logging.WARNING)
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.COMPLETED
        assert len(elevated.launches) == 1  # the refused launch never started a child
        flags = _flags(elevated.launches[0])
        assert flags & _DETACHED_PROCESS and flags & _CREATE_NEW_PROCESS_GROUP  # still off the console + Ctrl+C
        assert not flags & _CREATE_BREAKAWAY_FROM_JOB
        assert "breakaway" in caplog.text.lower() or "keep this session open" in caplog.text.lower()

    def test_any_other_launch_failure_is_launch_failed_with_no_retry(self, calls, elevated):
        elevated.launch_error = FileNotFoundError(2, "no such file")
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.LAUNCH_FAILED and run.result is None
        assert elevated.launches == []

    def test_off_windows_nothing_is_launched(self, monkeypatch, calls, elevated):
        monkeypatch.setattr("src.scheduler.elevation.sys.platform", "linux")
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.LAUNCH_FAILED
        assert elevated.launches == []


# --------------------------------------------------------------------------- #
# 2. The password: stdin only, never argv / env / logs                         #
# --------------------------------------------------------------------------- #


def test_the_password_goes_over_stdin_and_never_argv_env_or_logs(monkeypatch, calls, elevated, caplog, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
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
    launch = elevated.launches[0]
    sent = launch["input"]
    assert isinstance(sent, bytes) and json.loads(sent)["password"] == _SECRET  # it rode stdin, and only stdin
    assert all(_SECRET not in str(arg) for arg in launch["argv"])  # type: ignore[union-attr]
    env = launch["kwargs"].get("env")  # type: ignore[union-attr]
    assert env is None or all(_SECRET not in str(v) for v in env.values())
    assert _SECRET not in caplog.text
    assert dict(os.environ) == env_before and all(_SECRET not in v for v in os.environ.values())
    assert calls.shell == [] and calls.protect == []
    assert not (tmp_path / "hs").exists()


# --------------------------------------------------------------------------- #
# 3. The timeout: the child FINISHES; the parent reports what it can read back  #
# --------------------------------------------------------------------------- #


class TestTheTimeoutLetsTheChildFinish:
    def test_a_timeout_never_terminates_or_kills_the_child(self, calls, elevated):
        elevated.times_out = True
        run = windows.run_elevated_op({"op": "migrate_nightly"}, timeout_s=0.5)
        assert run.outcome.result is ElevationResult.TIMEOUT and run.result is None
        assert elevated.terminated == 0 and elevated.killed == 0

    def test_the_budget_bounds_the_wait(self, calls, elevated):
        windows.run_elevated_op({"op": "migrate_nightly"}, timeout_s=123.0)
        windows.run_elevated_op({"op": "grant_current_user"})
        assert [launch["timeout"] for launch in elevated.launches] == [123.0, windows._ELEV_TIMEOUT_S]

    def test_a_timed_out_move_is_unconfirmed_never_not_run(self, calls, elevated):
        elevated.times_out = True
        answer = migration_apply._elevate({"op": "migrate_nightly"})
        assert answer.kind is migration_apply.AnswerKind.UNCONFIRMED

    def test_a_timed_out_machine_setup_is_unconfirmed(self, monkeypatch, calls, elevated):
        elevated.times_out = True
        assert _machine_setup(monkeypatch).outcome is ProvisionOutcome.UNCONFIRMED

    def test_a_timed_out_delete_is_settled_by_the_read_back(self, monkeypatch, calls, elevated):
        elevated.times_out = True
        reads: list[str] = []

        def read(name: str) -> windows.ScheduleReadback:
            reads.append(name)
            return windows.ScheduleReadback(found=False)

        monkeypatch.setattr(windows, "read_schedule", read)
        ok, _msg = windows.delete_task_elevated("DistrictSync_Daily")
        assert reads == ["DistrictSync_Daily"]
        assert elevated.terminated == 0 and elevated.killed == 0
        assert ok is True


class TestTheResultChannel:
    def test_the_last_json_line_is_the_result(self, calls, elevated):
        elevated.answer = b'stray line\r\n{"ok": false, "message": "The elevated request was not valid."}\r\n'
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.result == {"ok": False, "message": "The elevated request was not valid."}

    @pytest.mark.parametrize(
        "answer",
        [b"", b"not json\n", b"[1, 2]\n", b'{"ok": true' + b" " * 70000 + b"}\n"],
        ids=["empty", "not-json", "not-an-object", "oversized"],
    )
    def test_an_unreadable_answer_is_no_result(self, answer, calls, elevated):
        elevated.answer = answer
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.COMPLETED and run.result is None

    def test_no_result_is_unconfirmed_for_the_caller(self, monkeypatch, calls, elevated):
        elevated.answer = b""
        assert _machine_setup(monkeypatch).outcome is ProvisionOutcome.UNCONFIRMED


# --------------------------------------------------------------------------- #
# 4. The child's stdin mode: the SAME dispatch, refusals and floor              #
# --------------------------------------------------------------------------- #


def _stdin_child(monkeypatch: pytest.MonkeyPatch, raw: bytes | None) -> tuple[int, list[dict]]:
    """Run ``--elevated-apply --stdin`` with ``raw`` on stdin; return the exit code and every emitted result."""
    emitted: list[dict] = []
    monkeypatch.setattr(elevated_apply, "_read_request_stdin", lambda: raw)
    monkeypatch.setattr(elevated_apply, "_claim_result_channel", lambda: 99)
    monkeypatch.setattr(elevated_apply, "_emit_result", lambda fd, value: emitted.append(value))
    code = elevated_apply.run_elevated_apply([elevated_apply.STDIN_REQUEST])
    return code, emitted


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


#: op -> the engine attribute the dispatch reaches (replaced, so nothing real runs).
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
def test_every_op_runs_through_the_childs_dispatch_from_stdin(op, monkeypatch):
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

    code, emitted = _stdin_child(monkeypatch, json.dumps({"op": op, "marker": op}).encode())
    assert code == 0
    assert reached == [{"op": op, "marker": op}]
    assert len(emitted) == 1 and emitted[0]["ok"] is True


class TestTheStdinRefusalLadder:
    def test_an_unreadable_stdin_is_missing(self, monkeypatch):
        assert _stdin_child(monkeypatch, None) == (0, [{"ok": False, "message": elevated_apply._MSG_REQUEST_MISSING}])

    def test_an_oversized_request_is_invalid(self, monkeypatch):
        raw = b"{" + b" " * (elevated_apply._MAX_REQUEST_BYTES + 1) + b"}"
        assert _stdin_child(monkeypatch, raw) == (0, [{"ok": False, "message": elevated_apply._MSG_REQUEST_INVALID}])

    @pytest.mark.parametrize("raw", [b"not json", b"\xff\xfe", b"[1, 2]", b""])
    def test_a_malformed_request_is_unreadable(self, monkeypatch, raw):
        out = _stdin_child(monkeypatch, raw)
        assert out == (0, [{"ok": False, "message": elevated_apply._MSG_REQUEST_UNREADABLE}])

    def test_an_unknown_op_is_unreadable(self, monkeypatch):
        out = _stdin_child(monkeypatch, b'{"op": "no-such-op"}')
        assert out == (0, [{"ok": False, "message": elevated_apply._MSG_REQUEST_UNREADABLE}])

    def test_an_invalid_field_is_invalid(self, monkeypatch):
        out = _stdin_child(monkeypatch, b'{"op": "set_update_mode", "extra": 1}')
        assert out == (0, [{"ok": False, "message": elevated_apply._MSG_REQUEST_INVALID}])

    def test_the_floor_is_the_childs_floor(self, monkeypatch):
        def boom(payload: dict) -> None:
            raise KeyError("surprise")

        monkeypatch.setattr(elevated_apply, "_do_grant_current_user", boom)
        out = _stdin_child(monkeypatch, b'{"op": "grant_current_user"}')
        assert out == (0, [{"ok": False, "message": elevated_apply._MSG_CHILD_FLOOR}])

    def test_the_two_path_form_is_unchanged(self):
        assert elevated_apply.run_elevated_apply(["only-one"]) == 2
        assert elevated_apply.run_elevated_apply([]) == 2


# --------------------------------------------------------------------------- #
# 5. Every op goes through the seam; only the seam seals, launches or reads    #
# --------------------------------------------------------------------------- #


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


def test_only_the_seam_seals_a_request_or_launches_a_child():
    """The ONE place that decides direct vs UAC: no caller may seal or launch on its own any more."""
    assert set(_calls_named("write_request")) == {"scheduler/windows.py:run_elevated_op"}
    assert set(_calls_named("run_elevated_child")) == {"scheduler/windows.py:run_elevated_op"}
    assert set(_calls_named("read_result")) == {"scheduler/windows.py:run_elevated_op"}
    assert set(_calls_named("run_detached")) == {"scheduler/windows.py:run_elevated_op"}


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
# 6. Not elevated -> the UAC child path, unchanged                             #
# --------------------------------------------------------------------------- #


class TestNotElevatedKeepsTheUacChild:
    def test_the_request_is_sealed_and_the_child_launched(self, monkeypatch, calls, spawn, not_elevated, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
        _child_writes(monkeypatch, calls, {"ok": True, "message": ""})
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.direct is False
        assert run.outcome.result is ElevationResult.COMPLETED
        assert run.result == {"ok": True, "message": ""}
        assert len(calls.protect) == 1 and len(calls.child) == 1
        assert spawn.launches == []  # never the direct child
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
# 7. Not elevated + the seal fails -> the refusal is keyed on the error class  #
# --------------------------------------------------------------------------- #


_ADVICE = elevation.ELEVATED_SHELL_ADVICE


def test_the_advice_names_the_elevated_shell_and_remote_sessions():
    assert "elevated (administrator) PowerShell or command prompt" in _ADVICE
    assert "remote PowerShell or SSH" in _ADVICE
    assert "DistrictSync.exe" in _ADVICE


class TestTheSealErrorClass:
    @pytest.fixture(autouse=True)
    def _hs(self, monkeypatch, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")

    @pytest.mark.parametrize("code", [_SEC_E_DELEGATION_REQUIRED, _NTE_BAD_KEY_STATE])
    def test_the_network_logon_codes_are_seal_unavailable(self, monkeypatch, calls, code):
        def protect(data: bytes) -> bytes:
            raise DpapiError("CryptProtectData", code)

        monkeypatch.setattr(elevation, "protect_blob", protect)
        with pytest.raises(elevation.SealUnavailable) as caught:
            elevation.write_request({"op": "grant_current_user"})
        assert caught.value.code == code

    def test_a_signed_code_from_windows_is_normalised(self, monkeypatch, calls):
        def protect(data: bytes) -> bytes:
            raise DpapiError("CryptProtectData", _SEC_E_DELEGATION_REQUIRED - (1 << 32))

        monkeypatch.setattr(elevation, "protect_blob", protect)
        with pytest.raises(elevation.SealUnavailable):
            elevation.write_request({"op": "grant_current_user"})

    def test_any_other_dpapi_error_is_not_the_elevated_shell_refusal(self, monkeypatch, calls, not_elevated, caplog):
        def protect(data: bytes) -> bytes:
            raise DpapiError("CryptProtectData", 87)

        monkeypatch.setattr(elevation, "protect_blob", protect)
        with pytest.raises(OSError) as caught:
            elevation.write_request({"op": "grant_current_user"})
        assert not isinstance(caught.value, elevation.SealUnavailable)
        caplog.set_level(logging.ERROR)
        assert provision_session.request_access() is GrantOutcome.UNAVAILABLE

    @pytest.mark.parametrize(("code", "shown"), [(_SEC_E_DELEGATION_REQUIRED, "0x80090345"), (87, "0x00000057")])
    def test_the_log_carries_the_windows_error_number(self, monkeypatch, calls, caplog, code, shown):
        def protect(data: bytes) -> bytes:
            raise DpapiError("CryptProtectData", code)

        monkeypatch.setattr(elevation, "protect_blob", protect)
        caplog.set_level(logging.ERROR)
        with pytest.raises(OSError):
            elevation.write_request({"op": "grant_current_user", "password": _SECRET})
        assert shown in caplog.text
        assert _SECRET not in caplog.text

    def test_a_plain_oserror_with_no_code_stays_generic(self, monkeypatch, calls):
        def protect(data: bytes) -> bytes:
            raise OSError("something else")

        monkeypatch.setattr(elevation, "protect_blob", protect)
        with pytest.raises(OSError) as caught:
            elevation.write_request({"op": "grant_current_user"})
        assert not isinstance(caught.value, elevation.SealUnavailable)


class TestSealFailureRefusesWithAdvice:
    @pytest.fixture(autouse=True)
    def _hs(self, monkeypatch, tmp_path):
        monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")

    def test_the_seam_reports_its_own_outcome_and_never_prompts(self, monkeypatch, calls, not_elevated, seal_fails):
        _child_writes(monkeypatch, calls, {"ok": True})
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.SEAL_UNAVAILABLE
        assert run.result is None and calls.child == [] and calls.shell == []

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
        assert _ADVICE in migration_apply.NOT_RUN_REASONS["needs_elevated_shell"]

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
# 8. The outcome mapping is identical on both paths                            #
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
def test_provision_mapping_is_identical_direct_and_via_uac(name, monkeypatch, calls, spawn, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, _RESULTS[name])
    via_uac = _machine_setup(monkeypatch)

    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    spawn.answer = json.dumps(_RESULTS[name]).encode() + b"\n"
    direct = _machine_setup(monkeypatch)
    assert direct == via_uac
    assert len(spawn.launches) == 1


@pytest.mark.parametrize("name", sorted(_RESULTS))
def test_grant_mapping_is_identical_direct_and_via_uac(name, monkeypatch, calls, spawn, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, _RESULTS[name])
    via_uac = provision_session.request_access()

    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    spawn.answer = json.dumps(_RESULTS[name]).encode() + b"\n"
    assert provision_session.request_access() is via_uac


def test_timeout_maps_identically_direct_and_via_uac(monkeypatch, calls, spawn, tmp_path):
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(windows, "runs_ops_directly", lambda: False)
    _child_writes(monkeypatch, calls, None, outcome=ElevationResult.TIMEOUT)
    via_uac = _machine_setup(monkeypatch)
    assert via_uac.outcome is ProvisionOutcome.UNCONFIRMED

    monkeypatch.setattr(windows, "runs_ops_directly", lambda: True)
    spawn.times_out = True
    assert _machine_setup(monkeypatch) == via_uac


# --------------------------------------------------------------------------- #
# 9. The preamble's user-file work is skipped when the session is elevated     #
# --------------------------------------------------------------------------- #


def _preamble_hits(monkeypatch: pytest.MonkeyPatch, *, elevated_session: bool) -> list[str]:
    import src.main as main_mod

    hits: list[str] = []
    monkeypatch.setattr(windows, "skips_profile_housekeeping", lambda: elevated_session)
    monkeypatch.setattr(main_mod, "migrate_legacy_data_dir", lambda: hits.append("migrate"))
    monkeypatch.setattr(main_mod, "_attach_parent_console", lambda: False)
    monkeypatch.setattr(main_mod, "pin_data_dir", lambda: hits.append("pin"))
    monkeypatch.setattr(main_mod, "_configure_cli_logging", lambda: hits.append("log_sink") or logging.getLogger("t"))
    monkeypatch.setattr("src.scheduler.elevation.sweep_orphans", lambda: hits.append("sweep") or 0)
    assert main_mod.cli(["--version"]) == 0
    return hits


class TestThePreambleWhenElevated:
    def test_an_elevated_cli_skips_the_migration_and_the_sweep_but_keeps_the_log(self, monkeypatch):
        hits = _preamble_hits(monkeypatch, elevated_session=True)
        assert "migrate" not in hits and "sweep" not in hits
        assert "log_sink" in hits and "pin" in hits

    def test_positive_twin_an_unelevated_cli_still_runs_both(self, monkeypatch):
        hits = _preamble_hits(monkeypatch, elevated_session=False)
        assert {"migrate", "sweep", "log_sink", "pin"} <= set(hits)

    def test_the_predicate_is_the_token(self, monkeypatch):
        assert _REAL_SKIPS_HOUSEKEEPING is not None
        monkeypatch.setattr(windows, "is_elevated", lambda: True)
        assert _REAL_SKIPS_HOUSEKEEPING() is True
        monkeypatch.setattr(windows, "is_elevated", lambda: False)
        assert _REAL_SKIPS_HOUSEKEEPING() is False

    @pytest.mark.parametrize(("path", "function"), [("src/ui_flet/launcher.py", "main"), ("src/main.py", "_cli")])
    @pytest.mark.parametrize("call", ["migrate_legacy_data_dir", "sweep_orphans"])
    def test_both_entry_points_guard_the_call(self, path, function, call):
        """The window (``launcher.main``) has the same guard as the CLI: each call sits under the predicate."""
        tree = ast.parse((_ROOT / path).read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function)
        guarded = False
        for node in ast.walk(fn):
            if not isinstance(node, ast.If):
                continue
            test_calls = {
                (c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", ""))
                for c in ast.walk(node.test)
                if isinstance(c, ast.Call)
            }
            if "skips_profile_housekeeping" not in test_calls:
                continue
            body_calls = {
                (c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", ""))
                for stmt in node.body
                for c in ast.walk(stmt)
                if isinstance(c, ast.Call)
            }
            guarded = guarded or call in body_calls
        assert guarded, f"{path}:{function} calls {call} outside the elevated-session guard"


# --------------------------------------------------------------------------- #
# 10. The grantee is the child's TOKEN, never the environment                  #
# --------------------------------------------------------------------------- #


class TestTheGranteeIsTheToken:
    def test_grant_current_user_grants_the_token_account_not_the_env(self, monkeypatch, tmp_path):
        root = tmp_path / "DistrictSync"
        for subtree in provisioning.PROTECTED_SUBTREES:
            (root / subtree.relative).mkdir(parents=True, exist_ok=True)
        granted: list[list[str]] = []
        monkeypatch.setenv("USERDOMAIN", "EVIL")
        monkeypatch.setenv("USERNAME", "mallory")
        monkeypatch.setattr(provisioning, "token_account", lambda: "CORP\\tokenadmin")
        monkeypatch.setattr(provisioning, "_refuse_under_override", lambda: None)
        monkeypatch.setattr(provisioning, "_machine_root", lambda: root)
        monkeypatch.setattr(provisioning.paths, "assert_machine_dir_trusted", lambda path: None)
        monkeypatch.setattr(provisioning, "_run_icacls", lambda args: granted.append(args) or 0)

        provisioning.apply_grant_current_user({"op": "grant_current_user"})
        assert granted, "positive twin: something was granted"
        assert all(args[2].startswith("CORP\\tokenadmin:") for args in granted)
        assert not any("mallory" in " ".join(args) for args in granted)

    def test_an_unreadable_token_refuses_rather_than_falling_back_to_the_env(self, monkeypatch):
        def broken() -> str:
            raise provisioning.AccountLookupError(1312)

        monkeypatch.setattr(provisioning, "token_account", broken)
        with pytest.raises(provisioning.ProvisionRefused) as caught:
            provisioning.setup_account_from_token()
        assert caught.value.step is provisioning.ProvisionStep.PRINCIPAL

    def test_provisioning_never_reads_the_env_account(self):
        source = Path(provisioning.__file__).read_text(encoding="utf-8")
        assert "current_run_as_user" not in source
        assert "os.environ" not in source and "getenv" not in source and "getpass" not in source
        assert "token_account()" in source  # positive twin: the token is read

    def test_the_child_floor_compares_against_the_token(self, monkeypatch, tmp_path):
        """``_refuse_per_user_install``: the env claims the service account, the token says the admin -> refused."""
        from src.scheduler import task_com

        monkeypatch.setenv("USERDOMAIN", "CORP")
        monkeypatch.setenv("USERNAME", "svc")
        monkeypatch.setattr(provisioning, "token_account", lambda: "CORP\\admin")
        monkeypatch.setattr(task_com, "runs_from_per_user_install", lambda exe: True)
        with pytest.raises(ValueError, match="per-user installed copy"):
            elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "CORP\\svc", "C:/x/DistrictSync.exe")
        monkeypatch.setattr(provisioning, "token_account", lambda: "CORP\\svc")
        elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "CORP\\svc", "C:/x/DistrictSync.exe")

    def test_an_unreadable_token_is_foreign_for_the_floor(self, monkeypatch):
        from src.scheduler import task_com

        def broken() -> str:
            raise provisioning.AccountLookupError(None)

        monkeypatch.setattr(provisioning, "token_account", broken)
        monkeypatch.setattr(task_com, "runs_from_per_user_install", lambda exe: True)
        with pytest.raises(ValueError, match="per-user installed copy"):
            elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "CORP\\svc", "C:/x/DistrictSync.exe")


# --------------------------------------------------------------------------- #
# 11. ONE real spawn (Windows): the pipe round trip, with an op the child      #
#     refuses before it touches anything                                       #
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(sys.platform != "win32", reason="the detached child is Windows-only")
def test_a_real_detached_child_round_trips_over_the_pipes(monkeypatch, tmp_path):
    """Not elevated by this test: the child gets the test's own token. ``no-such-op`` is refused at the dispatch."""
    monkeypatch.chdir(_ROOT)  # the dev child is ``python -m src.main``
    monkeypatch.setenv("DISTRICTSYNC_DATA_DIR", str(tmp_path / "profile"))
    argv = windows.direct_child_argv()
    run = elevation.run_detached(argv, json.dumps({"op": "no-such-op", "password": _SECRET}).encode(), timeout_s=120)
    assert run.outcome.result is ElevationResult.COMPLETED
    assert elevation.parse_result(run.output) == {"ok": False, "message": elevated_apply._MSG_REQUEST_UNREADABLE}
    assert all(_SECRET not in arg for arg in argv)
