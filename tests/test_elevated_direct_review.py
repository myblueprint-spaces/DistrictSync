"""DSYNC-119, second review of the direct (detached) child: one op at a time, honest timeouts, a scrubbed environment.

* M1 — the child holds a named mutex across ``_dispatch``; ``windows.run_elevated_op`` refuses to start a new op while
  it is held (``ElevationResult.BUSY``), and a direct-path TIMEOUT is "the change is still running; check again in a
  few minutes", never put-back or re-run advice.
* M2 — ``ElevatedRun.broke_away``; when the child had to stay in the session's job, the CLI adds one line telling the
  admin to keep the remote session open.
* L1 — the child's environment is a copy without the two password variables.
* L2 — the payload write is covered by the bounded wait (a writer thread), and an oversized payload is never sent.
* L3 — the per-user-install floor compares SIDs, not names.

Nothing real is elevated or started: ``Popen``, ``is_elevated`` and the mutex probe are mocked.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time

import pytest

from src.scheduler import elevated_apply, elevation, migration_apply, provision_session, provisioning, windows
from src.scheduler.elevation import ElevationOutcome, ElevationResult
from src.scheduler.provision_session import GrantOutcome, ProvisionOutcome
from src.scheduler.task_com import PrincipalKind
from src.utils.secret_env import SFTP_PASSWORD_ENV_VAR, TASK_PASSWORD_ENV_VAR
from tests._detached_fake import Spawn

_REAL_RUNS_DIRECTLY = windows.runs_ops_directly
_REAL_OP_IN_PROGRESS = getattr(elevation, "op_in_progress", None)
_BUSY = "A previous DistrictSync change is still running; wait for it to finish, then check again."
_STILL_RUNNING = "The change is still running; check again in a few minutes."
_IN_JOB = "Keep this remote session open until the command finishes; closing it can stop the change halfway."


@pytest.fixture
def spawn(monkeypatch: pytest.MonkeyPatch) -> Spawn:
    rec = Spawn()
    monkeypatch.setattr(elevation.subprocess, "Popen", rec.popen)
    monkeypatch.setattr("src.scheduler.elevation.sys.platform", "win32")
    return rec


@pytest.fixture
def elevated(monkeypatch: pytest.MonkeyPatch, spawn: Spawn) -> Spawn:
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: True)
    return spawn


@pytest.fixture
def uac(monkeypatch: pytest.MonkeyPatch, tmp_path) -> list[object]:
    """Not elevated: the UAC child seam is recorded and never reached in the busy tests."""
    launched: list[object] = []
    monkeypatch.setattr(windows, "runs_ops_directly", _REAL_RUNS_DIRECTLY)
    monkeypatch.setattr(windows, "is_elevated", lambda: False)
    monkeypatch.setattr("src.utils.paths.handshake_dir", lambda: tmp_path / "hs")
    monkeypatch.setattr(elevation, "protect_blob", lambda data: launched.append("sealed") or data)
    monkeypatch.setattr(elevation, "_set_owner_only_dacl", lambda path: None)

    def child(req, res, **_kw):
        launched.append("child")
        return ElevationOutcome(ElevationResult.TIMEOUT)

    monkeypatch.setattr(windows, "run_elevated_child", child)
    return launched


@pytest.fixture
def busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(elevation, "op_in_progress", lambda: True)


@pytest.fixture(autouse=True)
def _no_pending_notice() -> None:
    windows.take_in_job_notice()  # a notice left by another test never leaks into this one


def _machine_setup(monkeypatch) -> provision_session.ProvisionAttempt:
    monkeypatch.setattr(
        provision_session, "build_machine_setup_payload", lambda **kw: {"op": "machine_setup", "user": ""}
    )
    return provision_session.request_machine_setup(update_mode="notify", sftp=False, sftp_host="", sftp_username="")


# --------------------------------------------------------------------------- #
# M1a. The parent refuses to start an op while another one holds the mutex     #
# --------------------------------------------------------------------------- #


def test_the_advice_strings_are_the_agreed_wording():
    assert elevation.OP_BUSY_ADVICE == _BUSY
    assert elevation.STILL_RUNNING_ADVICE == _STILL_RUNNING
    assert elevation.IN_JOB_NOTICE == _IN_JOB
    assert windows._MSG_OP_BUSY == _BUSY and windows._MSG_STILL_RUNNING == _STILL_RUNNING


class TestBusyRefusesBeforeAnythingStarts:
    def test_elevated_nothing_is_spawned(self, elevated, busy):
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.BUSY and run.result is None
        assert elevated.launches == []

    def test_not_elevated_nothing_is_sealed_or_prompted(self, uac, busy):
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.BUSY
        assert uac == []

    def test_positive_twin_a_free_mutex_starts_the_child(self, elevated):
        assert windows.run_elevated_op({"op": "grant_current_user"}).outcome.result is ElevationResult.COMPLETED
        assert len(elevated.launches) == 1

    def test_a_child_that_found_the_mutex_held_is_busy_too(self, elevated):
        """The parent's probe and the child's lock can race; the child's own refusal reaches callers as BUSY."""
        elevated.answer = json.dumps({"ok": False, "message": elevated_apply._MSG_OP_BUSY}).encode() + b"\n"
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.outcome.result is ElevationResult.BUSY

    def test_the_probe_is_total(self, monkeypatch):
        assert _REAL_OP_IN_PROGRESS is not None
        monkeypatch.setattr("src.scheduler.elevation.sys.platform", "linux")
        assert _REAL_OP_IN_PROGRESS() is False

        def broken() -> bool:
            raise OSError("no kernel32")

        monkeypatch.setattr("src.scheduler.elevation.sys.platform", "win32")
        monkeypatch.setattr(elevation, "_probe_op_mutex", broken)
        assert _REAL_OP_IN_PROGRESS() is False  # fails open: the child's own lock is the backstop


class TestEveryCallerSaysWaitAndCheckAgain:
    def test_machine_setup(self, monkeypatch, elevated, busy):
        attempt = _machine_setup(monkeypatch)
        assert attempt.outcome is ProvisionOutcome.BUSY
        from src.scheduler import machine_setup

        assert machine_setup.MACHINE_SETUP_COPY["busy"] == _BUSY
        assert "busy" in machine_setup.MACHINE_SETUP_NOT_RUN

    def test_the_grant(self, elevated, busy):
        assert provision_session.request_access() is GrantOutcome.BUSY
        from src.ui_flet import grant_access

        assert _BUSY in grant_access.failure_copy(GrantOutcome.BUSY).detail

    def test_the_update_setting(self, elevated, busy):
        attempt = provision_session.request_update_mode("notify")
        assert attempt.outcome is ProvisionOutcome.BUSY
        from src.update import setting

        assert setting.apply_message("busy") == (False, _BUSY)

    def test_register_and_delete(self, monkeypatch, elevated, busy):
        from pathlib import Path

        ok, msg = windows.delete_task_elevated("DistrictSync_Daily")
        assert (ok, msg) == (False, _BUSY)
        monkeypatch.setattr(windows, "current_run_as_user", lambda: "CORP\\admin")
        ok, msg = windows._register_elevated(
            task_name="DistrictSync_Daily",
            user="CORP\\jane",
            kind=PrincipalKind.PASSWORD,
            run_time="03:00",
            exe_path=Path("C:/Program Files/DistrictSync/DistrictSync.exe"),
            arguments="--sis myedbc",
            working_dir=Path("C:/Program Files/DistrictSync"),
            run_as_password="pw",
            run_highest=True,
            wake_to_run=False,
        )
        assert (ok, msg) == (False, _BUSY)
        assert elevated.launches == []

    def test_remove_with_revoke(self, elevated, busy):
        attempt = provision_session.request_removal_with_revoke(
            "DistrictSync_Daily", user="CORP\\svc", kind=PrincipalKind.PASSWORD
        )
        assert attempt.ok is False and attempt.message == _BUSY
        assert attempt.revoke is provision_session.RevokeOutcome.NOT_REVOKED

    def test_the_move(self, elevated, busy):
        answer = migration_apply._elevate({"op": "migrate_nightly"})
        assert answer.kind is migration_apply.AnswerKind.NOT_RUN and answer.reason == "busy"
        assert _BUSY in migration_apply.NOT_RUN_REASONS["busy"]

    def test_the_headless_line(self):
        from src.scheduler import headless

        line = headless.provision_failure_line(provision_session.ProvisionAttempt(outcome=ProvisionOutcome.BUSY))
        assert _BUSY in line

    def test_the_window_classifier(self):
        from src.ui_flet.screens import setup
        from src.ui_flet.setup_errors import classify_schedule_error

        assert setup._PROVISION_OUTCOME_CANONICAL[ProvisionOutcome.BUSY] == windows._MSG_OP_BUSY
        assert setup._PROVISION_OUTCOME_CANONICAL[ProvisionOutcome.STILL_RUNNING] == windows._MSG_STILL_RUNNING
        for msg in (windows._MSG_OP_BUSY, windows._MSG_STILL_RUNNING):
            assert classify_schedule_error(msg, True, account_is_current=True, kind=PrincipalKind.PASSWORD) == msg


# --------------------------------------------------------------------------- #
# M1b. The child holds the mutex across _dispatch                              #
# --------------------------------------------------------------------------- #


class _Lock:
    def __init__(self, free: bool = True) -> None:
        self.free = free
        self.held = False
        self.entered = 0

    @contextlib.contextmanager
    def __call__(self):
        self.entered += 1
        self.held = self.free
        try:
            yield self.free
        finally:
            self.held = False


def _stdin_child(monkeypatch: pytest.MonkeyPatch, raw: bytes) -> list[dict]:
    emitted: list[dict] = []
    monkeypatch.setattr(elevated_apply, "_read_request_stdin", lambda: raw)
    monkeypatch.setattr(elevated_apply, "_claim_result_channel", lambda: 99)
    monkeypatch.setattr(elevated_apply, "_emit_result", lambda fd, value: emitted.append(value))
    assert elevated_apply.run_elevated_apply([elevated_apply.STDIN_REQUEST]) == 0
    return emitted


class TestTheChildHoldsTheMutex:
    def test_the_op_runs_with_the_lock_held_and_it_is_released_after(self, monkeypatch):
        lock = _Lock()
        seen: list[bool] = []
        monkeypatch.setattr(elevation, "op_lock", lock)
        monkeypatch.setattr(elevated_apply, "_do_grant_current_user", lambda payload: seen.append(lock.held))
        assert _stdin_child(monkeypatch, b'{"op": "grant_current_user"}') == [{"ok": True, "message": ""}]
        assert seen == [True] and lock.held is False and lock.entered == 1

    def test_a_held_lock_refuses_and_never_reaches_the_op(self, monkeypatch):
        lock = _Lock(free=False)
        reached: list[object] = []
        monkeypatch.setattr(elevation, "op_lock", lock)
        monkeypatch.setattr(elevated_apply, "_do_grant_current_user", reached.append)
        out = _stdin_child(monkeypatch, b'{"op": "grant_current_user"}')
        assert out == [{"ok": False, "message": elevated_apply._MSG_OP_BUSY}] and reached == []
        assert elevated_apply._MSG_OP_BUSY in elevated_apply.CHILD_REFUSALS

    def test_the_file_child_holds_it_too(self, monkeypatch, tmp_path):
        lock = _Lock()
        seen: list[bool] = []
        monkeypatch.setattr(elevation, "op_lock", lock)
        monkeypatch.setattr(elevation, "unprotect_blob", lambda data: data)
        monkeypatch.setattr(elevated_apply, "_do_grant_current_user", lambda payload: seen.append(lock.held))
        req, res = tmp_path / "r.req", tmp_path / "r.res"
        req.write_bytes(b'{"op": "grant_current_user"}')
        assert elevated_apply.run_elevated_apply([str(req), str(res)]) == 0
        assert seen == [True] and json.loads(res.read_text(encoding="utf-8"))["ok"] is True

    def test_a_refusal_before_the_dispatch_takes_no_lock(self, monkeypatch):
        lock = _Lock()
        monkeypatch.setattr(elevation, "op_lock", lock)
        _stdin_child(monkeypatch, b"not json")
        assert lock.entered == 0

    def test_off_windows_the_lock_is_always_free(self, monkeypatch):
        monkeypatch.setattr("src.scheduler.elevation.sys.platform", "linux")
        with elevation.op_lock() as held:
            assert held is True

    def test_the_mutex_name_is_global(self):
        assert elevation.OP_MUTEX_NAME == "Global\\DistrictSync.ElevatedOp"


# --------------------------------------------------------------------------- #
# M1c. A direct-path TIMEOUT: "still running; check again", never put-back      #
# --------------------------------------------------------------------------- #


class TestADirectTimeoutIsStillRunning:
    def test_the_move_is_still_running_not_unconfirmed(self, elevated):
        elevated.times_out = True
        answer = migration_apply._elevate({"op": "migrate_nightly"})
        assert answer.kind is migration_apply.AnswerKind.STILL_RUNNING

    def test_a_uac_timeout_stays_unconfirmed(self, monkeypatch, uac):
        answer = migration_apply._elevate({"op": "migrate_nightly"})
        assert answer.kind is migration_apply.AnswerKind.UNCONFIRMED

    def test_machine_setup_says_still_running(self, monkeypatch, elevated):
        elevated.times_out = True
        assert _machine_setup(monkeypatch).outcome is ProvisionOutcome.STILL_RUNNING
        from src.scheduler import machine_setup

        assert machine_setup.MACHINE_SETUP_COPY["still_running"] == _STILL_RUNNING

    def test_the_grant_says_still_running(self, elevated):
        elevated.times_out = True
        assert provision_session.request_access() is GrantOutcome.STILL_RUNNING
        from src.ui_flet import grant_access

        assert _STILL_RUNNING in grant_access.failure_copy(GrantOutcome.STILL_RUNNING).detail

    def test_delete_unconfirmed_by_the_read_back_says_still_running(self, monkeypatch, elevated):
        elevated.times_out = True
        monkeypatch.setattr(windows, "read_schedule", lambda name: windows.ScheduleReadback(found=True))
        assert windows.delete_task_elevated("DistrictSync_Daily") == (False, _STILL_RUNNING)

    def test_remove_with_revoke_unconfirmed_says_still_running(self, monkeypatch, elevated):
        elevated.times_out = True
        monkeypatch.setattr(windows, "read_schedule", lambda name: windows.ScheduleReadback(found=True))
        attempt = provision_session.request_removal_with_revoke(
            "DistrictSync_Daily", user="CORP\\svc", kind=PrincipalKind.PASSWORD
        )
        assert attempt.message == _STILL_RUNNING

    def test_a_uac_delete_timeout_keeps_its_own_message(self, monkeypatch, uac):
        monkeypatch.setattr(windows, "read_schedule", lambda name: windows.ScheduleReadback(found=True))
        assert windows.delete_task_elevated("DistrictSync_Daily") == (False, windows._MSG_ELEVATION_REMOVE_UNCONFIRMED)

    def test_the_headless_line(self):
        from src.scheduler import headless

        attempt = provision_session.ProvisionAttempt(outcome=ProvisionOutcome.STILL_RUNNING)
        assert _STILL_RUNNING in headless.provision_failure_line(attempt)


# --------------------------------------------------------------------------- #
# M2. broke_away, and the CLI's keep-the-session-open line                     #
# --------------------------------------------------------------------------- #


class TestTheInJobNotice:
    def test_a_child_that_broke_away_leaves_no_notice(self, elevated):
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.broke_away is True
        assert windows.take_in_job_notice() is None

    def test_a_child_kept_in_the_job_leaves_one_notice(self, elevated):
        elevated.refuse_breakaway = True
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.broke_away is False
        assert windows.take_in_job_notice() == _IN_JOB
        assert windows.take_in_job_notice() is None  # taken once

    def test_the_uac_path_never_leaves_one(self, uac):
        run = windows.run_elevated_op({"op": "grant_current_user"})
        assert run.broke_away is True and windows.take_in_job_notice() is None

    @pytest.mark.parametrize("command", ["_schedule_remove", "_machine_setup", "_schedule_register", "_migrate_apply"])
    def test_every_elevating_cli_command_prints_it(self, command):
        import ast
        from pathlib import Path

        tree = ast.parse((Path(__file__).resolve().parents[1] / "src" / "main.py").read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == command)
        called = {getattr(c.func, "id", getattr(c.func, "attr", "")) for c in ast.walk(fn) if isinstance(c, ast.Call)}
        assert "_print_in_job_notice" in called

    def test_the_cli_prints_the_line_after_the_result(self, monkeypatch, capsys):
        import src.main as main_mod
        from src.scheduler import headless

        def remove() -> tuple[int, str]:
            windows._remember_in_job()
            return 0, "The nightly was removed."

        monkeypatch.setattr(headless, "remove", remove)
        assert main_mod._schedule_remove() == 0
        out = capsys.readouterr().out.splitlines()
        assert out == ["The nightly was removed.", _IN_JOB]

    def test_positive_twin_no_notice_no_line(self, monkeypatch, capsys):
        import src.main as main_mod
        from src.scheduler import headless

        monkeypatch.setattr(headless, "remove", lambda: (0, "The nightly was removed."))
        main_mod._schedule_remove()
        assert capsys.readouterr().out.splitlines() == ["The nightly was removed."]


# --------------------------------------------------------------------------- #
# L1. The child's environment carries no password variable                     #
# --------------------------------------------------------------------------- #


def test_the_child_env_drops_both_password_variables(monkeypatch, elevated):
    monkeypatch.setenv(TASK_PASSWORD_ENV_VAR, "task-secret-L1")
    monkeypatch.setenv(SFTP_PASSWORD_ENV_VAR, "sftp-secret-L1")
    monkeypatch.setenv("DSYNC_L1_MARKER", "kept")
    windows.run_elevated_op({"op": "grant_current_user"})
    env = elevated.launches[0]["kwargs"]["env"]  # type: ignore[index]
    assert isinstance(env, dict)
    assert TASK_PASSWORD_ENV_VAR not in env and SFTP_PASSWORD_ENV_VAR not in env
    assert env["DSYNC_L1_MARKER"] == "kept"  # positive twin: everything else is inherited
    assert all("secret-L1" not in value for value in env.values())
    assert os.environ[TASK_PASSWORD_ENV_VAR] == "task-secret-L1"  # the parent's own environment is untouched


# --------------------------------------------------------------------------- #
# L2. The payload write is inside the bounded wait                              #
# --------------------------------------------------------------------------- #


class TestThePayloadWriteIsBounded:
    def test_a_child_that_never_reads_stdin_cannot_hang_the_parent(self, elevated):
        elevated.block_stdin = threading.Event()
        elevated.times_out = True
        started = time.monotonic()
        try:
            run = elevation.run_detached(["x"], b'{"op": "grant_current_user"}', timeout_s=0.2)
        finally:
            elevated.block_stdin.set()
        assert run.outcome.result is ElevationResult.TIMEOUT
        assert time.monotonic() - started < 5

    def test_the_payload_is_written_then_stdin_closed(self, elevated):
        run = elevation.run_detached(["x"], b'{"op": "grant_current_user"}', timeout_s=5)
        assert run.outcome.result is ElevationResult.COMPLETED
        assert elevated.launches[0]["input"] == b'{"op": "grant_current_user"}'
        assert elevated.launches[0].get("stdin_closed") is True

    def test_an_oversized_payload_is_never_sent(self, elevated):
        big = b"x" * (elevation.MAX_DIRECT_PAYLOAD_BYTES + 1)
        run = elevation.run_detached(["x"], big, timeout_s=5)
        assert run.outcome.result is ElevationResult.LAUNCH_FAILED
        assert elevated.launches == []

    def test_the_cap_is_the_childs_cap(self):
        assert elevation.MAX_DIRECT_PAYLOAD_BYTES == elevated_apply._MAX_REQUEST_BYTES


# --------------------------------------------------------------------------- #
# L3. The per-user-install floor compares SIDs                                  #
# --------------------------------------------------------------------------- #


class TestTheFloorComparesSids:
    def _floor(self, monkeypatch, *, token: str, sids: dict[str, str]) -> None:
        from src.scheduler import task_com

        def lookup(name: str) -> str:
            if name.lower() not in sids:
                raise provisioning.AccountLookupError(1332)
            return sids[name.lower()]

        monkeypatch.setattr(provisioning, "account_sid", lookup)
        monkeypatch.setattr(provisioning, "token_sid", lambda: token)
        monkeypatch.setattr(task_com, "runs_from_per_user_install", lambda exe: True)

    def test_two_spellings_of_one_account_are_the_same_account(self, monkeypatch):
        self._floor(monkeypatch, token="S-1-5-21-1-1", sids={"corp\\svc": "S-1-5-21-1-1"})
        elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "Corp\\SVC", "C:/x/D.exe")

    def test_the_same_name_with_a_different_sid_is_foreign(self, monkeypatch):
        self._floor(monkeypatch, token="S-1-5-21-1-1", sids={"corp\\svc": "S-1-5-21-2-1"})
        with pytest.raises(ValueError, match="per-user installed copy"):
            elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "CORP\\svc", "C:/x/D.exe")

    def test_an_unresolvable_account_is_foreign(self, monkeypatch):
        self._floor(monkeypatch, token="S-1-5-21-1-1", sids={})
        with pytest.raises(ValueError, match="per-user installed copy"):
            elevated_apply._refuse_per_user_install(PrincipalKind.PASSWORD, "CORP\\ghost", "C:/x/D.exe")

    def test_the_floor_never_compares_names(self):
        import inspect

        source = inspect.getsource(elevated_apply._refuse_per_user_install)
        assert "token_sid()" in source and "casefold" not in source
