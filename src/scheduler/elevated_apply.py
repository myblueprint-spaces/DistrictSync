"""The elevated child — ``DistrictSync --elevated-apply <request> <result>`` (plan 0041 S1b).

The unattended (stored-password / RunLevel Highest) schedule paths need ONE elevated
process. Until S1b that child was ``powershell.exe -EncodedCommand`` running a bootstrap
script; it is now **DistrictSync itself**, running THIS module — which executes the very
same ``task_com`` functions the direct path uses. The single-source property the old PS
``_register_body`` text-sharing protected is now structural: registration logic exists
once, in Python, on both sides of the UAC boundary.

**Dispatch-first, minimal child (Round-1 security blocker, plan 0041).** ``src/main.py``
recognises ``--elevated-apply`` by an argv check ABOVE its CLI preamble, so this module
runs with NONE of the preamble's side effects: no legacy-profile migration, no console
attach, no log-sink configuration, no orphan sweep. An elevated process performing
best-effort filesystem work in user-writable directories is an EoP surface; this child
touches the DPAPI request it reads and the result it writes — plus, for a ``provision`` that
asked for it (DSYNC-33), the schedule check's one-shot task and its marker in the shared
``runs`` folder, both deleted before it exits (``schedule_check.run_check``) — and diagnostics
ride the result file, never a log sink it would have to configure.

**Fail-closed ladder** (mirrors the retired PS bootstrap, pinned by the refusal table in
``tests/test_elevated_apply.py``):

* wrong argument count → exit 2 (no result path is trustworthy, so nothing is written);
* request missing / oversized / unreadable → a refusal result, exit 0;
* the request cannot be READ (``PermissionError`` — the owner-only DACL refuses a DIFFERENT
  administrator) **or** DPAPI unprotect fails (cross-SID consent — a DIFFERENT admin clicked
  Yes) → the ``DSYNC_DIFFERENT_ACCOUNT`` sentinel result, exit 0 — the parent maps it to the
  canonical different-account message. The read rung MUST precede the generic ``OSError``
  one, or the cross-account case surfaces as "the request was missing" (defect A8);
* malformed payload / unknown op / invalid field values → a refusal result, exit 0;
* the ``task_com`` call raises → ``{ok: False, message: <canonical>}``;
* success → ``{ok: True}`` — and, after a ``provision`` whose payload asked for the schedule
  check (DSYNC-33), ``{ok: True, check: {verdict, code, batch_right, installed}}``: three
  enum values and one integer, never free text, a path or an account.

The child ALWAYS exits 0 on a written result: the parent's verdict comes from the result
file plus the read-back confirm (D5 — a child exit code is never trusted as success).
**Every input is re-validated here** even though the parent validated it too: the child is
the privileged half, and a request file is attacker-influencable in ways argv is not.

The password exists in this process only as the payload field handed to
``task_com.register_task_definition`` (an in-process BSTR to ``RegisterTaskDefinition``) —
never argv, never env, never the result, and there is no logger here to leak it to.

**The same child, started directly (DSYNC-119): ``--elevated-apply --stdin``.** When the parent is ALREADY
elevated, ``windows.run_elevated_op`` starts THIS entry point by ``CreateProcess`` (no prompt, no DPAPI seal: over a
WinRM / SSH network logon the seal cannot be made) as a detached child that a dropped session, Ctrl+C or a closed
window cannot stop halfway. The payload arrives as JSON on STDIN (an anonymous pipe only the parent and this child
hold), runs through the very same :func:`_dispatch`, and the result is written as ONE JSON line to STDOUT
(:func:`_emit_result`, on a private copy of the stdout handle; anything else that writes to stdout goes to the null
device). There is no request file and so no cross-account rung: a direct child runs under the parent's own token.
One body for both paths: the ops, their re-validation, refusals and floor cannot drift between the two launches.
The grantee of every "this account" grant is read from THIS process's token (``provisioning.token_account``), never
from ``%USERDOMAIN%\\%USERNAME%``, which a child inherits from whoever started it.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.scheduler import task_com

# The request file is DPAPI-sealed by the parent and small; anything larger is not ours.
_MAX_REQUEST_BYTES = 64 * 1024

#: DSYNC-119: ``--elevated-apply --stdin`` is the DIRECT child (an already-elevated parent): the payload on stdin,
#: the result on stdout. The ONE spelling, shared with ``windows.direct_child_argv``.
STDIN_REQUEST = "--stdin"

# The cross-SID sentinel — MUST match what src/scheduler/windows.py maps to
# _MSG_DIFFERENT_ACCOUNT (the contract the retired PS bootstrap established).
DIFFERENT_ACCOUNT_SENTINEL = "DSYNC_DIFFERENT_ACCOUNT"

_REQUIRED_REGISTER_FIELDS = frozenset(
    {"op", "task_name", "exe", "arguments", "working_dir", "run_time", "user", "kind", "run_highest", "wake_to_run"}
)

# ``provision`` registers the nightly as its last step, so it carries every register field
# PLUS the per-user profile the parent resolved (which the child re-derives and cross-checks
# — a request file is attacker-influencable in ways argv is not).
_REQUIRED_PROVISION_FIELDS = _REQUIRED_REGISTER_FIELDS | {"source_data_dir"}

# The child's OWN refusal vocabulary — named so the classifier can decide each one explicitly
# (plan 0047) instead of matching a literal typed twice. Every value is admin-facing copy and
# must stay free of the markers `messages.carries_foreign_marker` guards (pinned in the tests).
_MSG_REQUEST_INVALID = "The elevated request was not valid."
# GENUINELY absent — swept, or never written. Since plan 0047 a request the child cannot READ
# (a different administrator answered the prompt, so the owner-only DACL refuses it) no longer
# lands here: that is the DIFFERENT_ACCOUNT_SENTINEL rung below (defect A8, SD51 2026-09-16).
_MSG_REQUEST_MISSING = "The elevated request was missing."
_MSG_REQUEST_UNREADABLE = "The elevated request could not be read."
_MSG_CHILD_FLOOR = "The schedule change failed in the elevated step."
# DSYNC-119 review 2 (M1): another elevated op holds ``elevation.OP_MUTEX_NAME``; this op never started. The parent's
# seam (``windows.run_elevated_op``) turns it into ``ElevationResult.BUSY`` by exact equality.
_MSG_OP_BUSY = "A previous DistrictSync change is still running."

CHILD_REFUSALS: tuple[str, ...] = (
    _MSG_REQUEST_INVALID,
    _MSG_REQUEST_MISSING,
    _MSG_REQUEST_UNREADABLE,
    _MSG_CHILD_FLOOR,
    _MSG_OP_BUSY,
)


class _MemoryResult:
    """The stdin mode's result sink (DSYNC-119): what the file child would have written, held until it is emitted.

    The direct child (``--elevated-apply --stdin``) runs the very same :func:`_dispatch` the file child runs, and every
    result goes through the very same :func:`_write_result`, so the two launches cannot drift in shape and the
    refusal-vocabulary scan over ``_write_result`` calls still sees every refusal.
    """

    def __init__(self) -> None:
        self.value: dict[str, object] | None = None


def _write_result(
    res_path: Path | _MemoryResult,
    ok: bool,
    message: str = "",
    *,
    check: dict[str, object] | None = None,
    batch_right: str | None = None,
    access_kept: bool = False,
) -> None:
    """Atomic plaintext result — temp + ``os.replace`` so the parent never sees a partial.

    The result carries NO secret by design (the parent's ``read_result`` cap and the D5
    handshake both assume that), so plain UTF-8 JSON is correct here. ``check`` is the
    schedule check's BOUNDED wire form (``ScheduleCheck.to_wire``) and is present only when a
    check ran — every other result keeps its exact pre-DSYNC-33 shape. ``batch_right`` (DSYNC-111) is one
    ``RightState`` value, present only after a PASSWORD-account provision.
    """
    result: dict[str, object] = {"ok": ok, "message": message}
    if check is not None:
        result["check"] = check
    if batch_right is not None:
        result["batch_right"] = batch_right
    if access_kept:  # DSYNC-116: a NEW grant the move could not take back (one boolean; no account)
        result["access_kept"] = True
    payload = json.dumps(result)
    if isinstance(res_path, _MemoryResult):
        # Through JSON exactly as the parent's ``read_result`` would see the file: the same types, no aliasing.
        res_path.value = json.loads(payload)
        return
    tmp = res_path.with_name(res_path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, res_path)


def run_elevated_apply(args: list[str]) -> int:
    """The child entry. Returns the process exit code (0 whenever a result was written)."""
    if args == [STDIN_REQUEST]:
        return _apply_from_stdin()
    if len(args) != 2:
        return 2  # no trustworthy result path — the parent resolves via read-back

    res_path = Path(args[1])
    try:
        return _apply(Path(args[0]), res_path)
    except Exception:  # noqa: BLE001 - the child floor: a written refusal beats a traceback
        with contextlib.suppress(OSError):
            _write_result(res_path, False, _MSG_CHILD_FLOOR)
        return 0


def _apply(req_path: Path, res_path: Path) -> int:
    # Lazy, like every other import here: ``provisioning`` imports ``windows``, which
    # imports THIS module for the cross-SID sentinel, so a module-level import would close
    # the cycle at whichever of the three got imported first.
    from src.scheduler import elevation

    # --- read + unseal the request (fail closed at every rung) ----------------------
    try:
        if req_path.stat().st_size > _MAX_REQUEST_BYTES:
            _write_result(res_path, False, _MSG_REQUEST_INVALID)
            return 0
        sealed = req_path.read_bytes()
    except PermissionError:
        # A8 (SD51, 2026-09-16): the request is sealed under the SIGNED-IN user's profile with
        # an owner-only DACL (elevation.write_request). A DIFFERENT administrator answering the
        # UAC prompt is refused the READ — so a refused read IS the cross-account signature, and
        # it must fail closed on the SAME sentinel the DPAPI rung below uses. PermissionError is
        # an OSError subclass, so this rung MUST precede the generic one.
        _write_result(res_path, False, DIFFERENT_ACCOUNT_SENTINEL)
        return 0
    except OSError:
        _write_result(res_path, False, _MSG_REQUEST_MISSING)
        return 0

    try:
        raw = elevation.unprotect_blob(sealed)
    except OSError:
        # DPAPI CurrentUser under a DIFFERENT SID than the one that sealed it — the
        # consenting admin is not the requesting user. Fail CLOSED with the sentinel.
        _write_result(res_path, False, DIFFERENT_ACCOUNT_SENTINEL)
        return 0

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        _write_result(res_path, False, _MSG_REQUEST_UNREADABLE)
        return 0
    if not isinstance(payload, dict):
        _write_result(res_path, False, _MSG_REQUEST_UNREADABLE)
        return 0

    _dispatch_locked(payload, res_path)
    return 0


def _apply_from_stdin() -> int:
    """``--elevated-apply --stdin``: the DIRECT child (DSYNC-119). Payload on stdin, ONE result line on stdout. Total.

    The same fail-closed ladder as the file child, minus the two rungs that only a sealed file has (the DPAPI unseal
    and the cross-account read): a read failure is ``_MSG_REQUEST_MISSING``, an oversized request
    ``_MSG_REQUEST_INVALID``, an unparseable or non-object one ``_MSG_REQUEST_UNREADABLE``, then :func:`_dispatch`.
    The stdout handle is claimed FIRST, so nothing else this process prints can be mistaken for the result.
    """
    out = _claim_result_channel()
    sink = _MemoryResult()
    try:
        raw = _read_request_stdin()
        if raw is None:
            _write_result(sink, False, _MSG_REQUEST_MISSING)
        elif len(raw) > _MAX_REQUEST_BYTES:
            _write_result(sink, False, _MSG_REQUEST_INVALID)
        else:
            payload = _decode_request(raw)
            if payload is None:
                _write_result(sink, False, _MSG_REQUEST_UNREADABLE)
            else:
                _dispatch_locked(payload, sink)
    except Exception:  # noqa: BLE001 - the child floor: a written refusal beats a traceback
        _write_result(sink, False, _MSG_CHILD_FLOOR)
    if sink.value is None:
        _write_result(sink, False, _MSG_CHILD_FLOOR)
    _emit_result(out, sink.value or {"ok": False, "message": _MSG_CHILD_FLOOR})
    return 0


def _decode_request(raw: bytes) -> dict[str, object] | None:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:  # UnicodeDecodeError and JSONDecodeError are both ValueErrors
        return None
    return payload if isinstance(payload, dict) else None


def _read_request_stdin() -> bytes | None:  # pragma: no cover - the real pipe; exercised by the Windows round trip
    """Read the whole request from stdin (fd 0), at most one byte past the cap. ``None`` when it cannot be read."""
    chunks: list[bytes] = []
    size = 0
    try:
        while size <= _MAX_REQUEST_BYTES:
            chunk = os.read(0, _MAX_REQUEST_BYTES + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError:
        return None
    return b"".join(chunks)


def _claim_result_channel() -> int | None:  # pragma: no cover - fd plumbing; exercised by the Windows round trip
    """Keep a private copy of stdout for the result and point fd 1 at the null device. ``None`` = no stdout."""
    try:
        private = os.dup(1)
    except OSError:
        return None
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null, 1)
        finally:
            os.close(null)
    except OSError:
        pass  # the result still goes to the private copy; a stray line before it is skipped by the parent's parser
    return private


def _emit_result(fd: int | None, value: dict[str, object]) -> None:  # pragma: no cover - the real pipe
    """Write the result as ONE JSON line to the claimed stdout. A parent that has gone away is not an error."""
    if fd is None:
        return
    data = (json.dumps(value) + "\n").encode("utf-8")
    with contextlib.suppress(OSError):
        while data:
            written = os.write(fd, data)
            data = data[written:]
    with contextlib.suppress(OSError):
        os.close(fd)


def _dispatch_locked(payload: dict[str, object], res_path: Path | _MemoryResult) -> None:
    """:func:`_dispatch` with ``elevation.OP_MUTEX_NAME`` held for its whole length (DSYNC-119 review 2, M1).

    Both launches come through here, AFTER the request is read and parsed (a refusal before that takes no lock). When
    another op holds the mutex this op never starts: it writes ``_MSG_OP_BUSY`` and changes nothing.
    """
    from src.scheduler import elevation

    with elevation.op_lock() as held:
        if not held:
            _write_result(res_path, False, _MSG_OP_BUSY)
            return
        _dispatch(payload, res_path)


def _dispatch(payload: dict[str, object], res_path: Path | _MemoryResult) -> None:
    """Run the op ``payload`` names and write its result: ONE body for the file child and the stdin child."""
    from src.scheduler import provisioning, task_com

    # --- dispatch (re-validating EVERYTHING in the privileged half) ------------------
    op = payload.get("op")
    check: dict[str, object] | None = None
    batch: str | None = None
    try:
        if op == "register":
            _do_register(payload)
        elif op == "delete":
            _do_delete(payload)
        elif op == "provision":
            _do_provision(payload)
            check = _schedule_check(payload)
            batch = _batch_right(payload)
        elif op == "machine_setup":
            _do_machine_setup(payload)
        elif op == "set_update_mode":
            _do_set_update_mode(payload)
        elif op == "grant_current_user":
            _do_grant_current_user(payload)
        elif op == "prune_principal":
            _do_prune_principal(payload)
        elif op == "migrate_nightly":
            # DSYNC-116: probe, delete, confirm missing, register, or put the old one back. Validated before any
            # change (a ValueError below means nothing was touched); total after that. The bounded stage id is the
            # whole message, and the probe's bounded wire form rides ``check``: never an account or a password.
            from src.scheduler import migration_move

            moved = migration_move.run_in_child(payload)
            _write_result(
                res_path,
                moved.stage is migration_move.MoveStage.MOVED,
                moved.stage.value,
                check=moved.wire(),
                access_kept=moved.access_kept,
            )
            return
        else:
            _write_result(res_path, False, _MSG_REQUEST_UNREADABLE)
            return
    except provisioning.ProvisionRefused as exc:
        # A BOUNDED step id (plus an icacls exit code where one exists) and nothing else —
        # never a resolved path, never stderr, never either of the two passwords the
        # provision payload can carry. Ordered ABOVE the task_com rung only for clarity;
        # the two exception types are unrelated.
        _write_result(res_path, False, exc.message)
        return
    except task_com.TaskComError as exc:
        _write_result(res_path, False, exc.message)
        return
    except ImportError:
        _write_result(res_path, False, task_com.MSG_COM_UNAVAILABLE)
        return
    except ValueError:
        # A validator refusal — the payload asked for something the app never asks for.
        _write_result(res_path, False, _MSG_REQUEST_INVALID)
        return

    _write_result(res_path, True, check=check, batch_right=batch)


def _schedule_check(payload: dict[str, object]) -> dict[str, object] | None:
    """Prove the nightly can start, when the parent asked (DSYNC-33). ``None`` = not asked.

    Runs only AFTER ``_do_provision`` returned — i.e. the nightly is registered — and inside
    this same elevated process, so the admin answers ONE UAC prompt for both. The check is
    advisory and total (``schedule_check.run_for_payload`` never raises): whatever it finds,
    the op still reports ``ok`` and the nightly stays registered.
    """
    from src.scheduler import schedule_check

    if not schedule_check.requested(payload):
        return None
    return schedule_check.run_for_payload(payload).to_wire()


def _batch_right(payload: dict[str, object]) -> str | None:
    """A PASSWORD account's 'Log on as a batch job' state, read HERE because the LSA refuses an unelevated caller.

    DSYNC-111. Only after ``_do_provision`` returned (the nightly is registered), only for the PASSWORD kind (a gMSA's
    read rides the schedule check), and through the ONE seam ``batch_right.read_right`` — which is bounded and total
    and only ever READS the policy. One enum value crosses back; never the account. ``None`` = not read, or read as
    UNKNOWN (which the parent treats the same) — so an unread right leaves the result's pre-DSYNC-111 shape.
    """
    from src.scheduler import batch_right, task_com
    from src.scheduler.schedule_check import RightState

    try:
        kind = task_com.PrincipalKind(str(payload.get("kind", "")))
        if kind is not task_com.PrincipalKind.PASSWORD:
            return None
        user = task_com.validate_principal_account(kind, str(payload["user"]))
        state = batch_right.read_right(user)
        return None if state is RightState.UNKNOWN else state.value
    except Exception:  # noqa: BLE001 - advisory: the nightly is registered; an unread right is the parent's UNKNOWN
        return None


def _do_register(payload: dict[str, object]) -> None:
    """Register the nightly in the privileged half: :func:`register_params`, then the ONE registration call."""
    from src.scheduler import task_com

    task_com.register_task_definition(register_params(payload))


def register_params(payload: dict[str, object]) -> task_com.RegisterParams:
    """Re-validate a register payload BY KIND and build the command (``ValueError`` on any refusal).

    Split out of :func:`_do_register` (DSYNC-116) so ``--migrate --apply``'s op can validate BOTH registrations it may
    make (the new nightly, and the old one it puts back if that fails) before it changes anything, through the same
    validators every elevated registration uses.

    **The account validator is chosen by the declared kind, and that is the make-or-break
    line of plan 0049 S-3.** Until then this called ``validate_run_as_user`` unconditionally
    — a deliberate fail-closed floor, and correct for the two kinds that existed. But that
    validator's charset has no ``$`` in it, and EVERY unattended registration comes through
    this function (a non-elevated ``register_task`` self-elevates for both unattended kinds),
    so a managed service account would have been refused here no matter what the rest of the
    engine could express. One validator per kind is what makes the third kind reachable —
    and it narrows the floor rather than widening it: a password-logon account still cannot
    carry a ``$``, and a service account still cannot be anything but ``DOMAIN\\name$``.

    An unknown ``kind`` string raises ``ValueError`` from the enum call itself, which
    ``_apply`` maps to ``_MSG_REQUEST_INVALID`` — a request naming a principal shape this
    build does not have is refused, never coerced into one it does.
    """
    from src.scheduler import task_com  # noqa: F811 - the runtime import; the module-level one is TYPE_CHECKING only
    from src.utils.validators import validate_run_time, validate_task_name

    if not set(payload) >= _REQUIRED_REGISTER_FIELDS:
        raise ValueError("missing fields")
    wake_to_run = _strict_bool(payload["wake_to_run"])
    task_name = validate_task_name(str(payload["task_name"]))
    run_time = str(payload["run_time"])
    validate_run_time(run_time)
    password = payload.get("password") or None  # ONE spelling of "no password" (0046 A1)
    kind = task_com.PrincipalKind(str(payload["kind"]))
    # UNCONDITIONAL, and now kind-aware: this module promises to re-validate every input in
    # the privileged half, and ``user`` is the field that names the principal an elevated
    # registration creates. It used to be validated only when a password was present — the
    # one input whose absence is exactly the case worth refusing.
    user = task_com.validate_principal_account(kind, str(payload["user"]))
    exe = str(payload["exe"])
    _refuse_per_user_install(kind, user, exe)

    return task_com.RegisterParams(
        task_name=task_name,
        exe=exe,
        arguments=str(payload["arguments"]),
        working_dir=str(payload["working_dir"]),
        run_time=run_time,
        user=user,
        password=str(password) if password is not None else None,
        kind=kind,
        run_highest=bool(payload["run_highest"]),
        wake_to_run=wake_to_run,
    )


def _strict_bool(value: object) -> bool:
    """A payload flag that must be a JSON boolean — anything else is refused (DSYNC-37).

    ``bool(value)`` would read the string ``"false"`` as True and wake a computer the admin
    asked us not to. The parent always writes a real boolean, so a non-boolean here is a
    request this build did not write; the ``ValueError`` maps to ``_MSG_REQUEST_INVALID``.
    """
    if not isinstance(value, bool):
        raise ValueError("not a boolean")
    return value


def _do_delete(payload: dict[str, object]) -> None:
    from src.scheduler import task_com
    from src.utils.validators import validate_task_name

    task_com.delete_task_by_name(validate_task_name(str(payload.get("task_name", ""))))


# --------------------------------------------------------------------------- #
# Machine scope (plan 0049 S-1b-i). NOTHING in the app reaches these yet —      #
# Schedule-time dispatch is S-2. The engine is in src/scheduler/provisioning.py.#
# --------------------------------------------------------------------------- #


def _refuse_per_user_install(kind: object, user: str, exe: str) -> None:
    """Plan 0055 G0, the privileged half's own floor: a per-user installed copy cannot run as another account.

    Raises ``ValueError`` (``_apply`` maps it to ``_MSG_REQUEST_INVALID``); the parent's own checks refuse first.
    "This account" is the SID in THIS process's token (``provisioning.token_sid``, DSYNC-119 review), compared with
    the SID ``user`` resolves to (review 2, L3) — never a name, which has several spellings (``DOMAIN\\name``, a UPN,
    a renamed account), and never ``%USERDOMAIN%\\%USERNAME%``, which a child inherits from its parent's environment.
    A token or an account that cannot be resolved counts as foreign, so the floor fails closed. Imported lazily:
    ``windows`` imports this module at module level.
    """
    from src.scheduler import provisioning, task_com

    try:
        same = provisioning.token_sid().upper() == provisioning.account_sid(user).upper()
    except (LookupError, OSError):
        same = False
    foreign = kind is task_com.PrincipalKind.MANAGED_SERVICE_ACCOUNT or not same
    if foreign and task_com.runs_from_per_user_install(exe):
        raise ValueError("a per-user installed copy cannot run as another account")


def _do_provision(payload: dict[str, object]) -> None:
    """Provision this computer for a shared profile, then register the nightly into it.

    The registration is handed to ``apply_provision`` as a callable rather than repeated
    there, so the task is created by the SAME re-validating ``_do_register`` the plain
    ``register`` op uses — the structural single source, and the reason a bad password
    still surfaces as its ``task_com`` canonical instead of a provisioning step id.

    **The task fields are validated BEFORE the sequence starts, not only inside that
    callable.** Registration is step 8, i.e. AFTER the HKLM commit — so a payload carrying
    (say) a malformed ``run_time`` would otherwise permanently switch the install to
    machine scope and only then refuse, leaving a provisioned computer with no nightly.
    Validating here keeps the whole operation a no-op for a malformed request. The
    callable still re-validates: this is a pre-flight, not a replacement for the floor.

    ``kind`` joins that pre-flight for exactly the same reason (plan 0049 S-3). It is also
    read much earlier than step 8 — ``apply_provision`` needs it to decide which validator
    the principal's name goes through before it grants that principal anything on disk — so
    an unrecognised value must refuse here, not halfway through a DACL.
    """
    from src.scheduler import provisioning, task_com
    from src.utils.validators import validate_run_time, validate_task_name

    if not set(payload) >= _REQUIRED_PROVISION_FIELDS:
        raise ValueError("missing fields")
    validate_task_name(str(payload["task_name"]))
    validate_run_time(str(payload["run_time"]))
    kind = task_com.PrincipalKind(str(payload["kind"]))  # an unknown kind refuses the whole op
    _strict_bool(payload["wake_to_run"])  # DSYNC-37: refused BEFORE the HKLM commit, like run_time
    # Plan 0055 G0: refused BEFORE the HKLM commit too - registration is step 8, after the switch, the
    # DACLs and the sealed secret, so a refusal there would leave a provisioned computer with no nightly.
    _refuse_per_user_install(kind, str(payload["user"]), str(payload["exe"]))
    provisioning.apply_provision(
        payload, register=lambda: _do_register({**payload, "op": "register"}), update_mode=None
    )
    # DSYNC-115: the new nightly is registered, so an earlier account's recorded grants are retired (a principal
    # switch). Total: a grant that cannot be revoked stays recorded for the next Remove.
    provisioning.prune_retired_grants(payload)


#: Plan 0055 M2: what a ``machine_setup`` request must carry.
_REQUIRED_MACHINE_SETUP_FIELDS = frozenset({"op", "source_data_dir", "user", "update_mode"})


def _do_machine_setup(payload: dict[str, object]) -> None:
    """Provision the shared profile with no nightly task, and write the update mode (plan 0055 M2).

    Validated BEFORE the sequence starts, as ``_do_provision`` is: an unknown update mode or a named principal must
    refuse the whole op, never switch the computer to machine scope and then refuse.
    """
    from src.scheduler import provisioning
    from src.update import policy

    if not set(payload) >= _REQUIRED_MACHINE_SETUP_FIELDS:
        raise ValueError("missing fields")
    policy.parse_update_mode(payload["update_mode"])
    if str(payload["user"]).strip():
        raise ValueError("machine setup grants no other account")
    provisioning.apply_machine_setup(payload)


def _do_set_update_mode(payload: dict[str, object]) -> None:
    """Change ONLY the machine update mode (plan 0055 U1b); nothing else is touched."""
    from src.scheduler import provisioning

    if set(payload) != {"op", "update_mode"}:
        raise ValueError("unexpected fields")
    provisioning.apply_update_mode(payload)


def _do_grant_current_user(payload: dict[str, object]) -> None:
    from src.scheduler import provisioning

    provisioning.apply_grant_current_user(payload)


def _do_prune_principal(payload: dict[str, object]) -> None:
    from src.scheduler import provisioning
    from src.utils.validators import validate_task_name

    validate_task_name(str(payload.get("task_name", "")))
    provisioning.apply_prune_principal(payload)
