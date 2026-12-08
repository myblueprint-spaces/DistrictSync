"""Windows Task Scheduler integration — in-process COM, zero child processes (plan 0041).

Creates a daily scheduled task that runs the DistrictSync CLI at a specified time.
Every steady-state operation — register, read-back, delete — drives the Task Scheduler
COM API through ``src/scheduler/task_com.py`` (the why, the wrapped-HRESULT trap, and
the apartment-lifetime rules live there): **no ``powershell.exe``, no ``schtasks.exe``,
no ``-EncodedCommand``, no console-flash risk** — the transport chain Bitdefender ATC
flagged live on 2026-08-04 is gone end to end (S1a moved read/delete; S1b moved
registration + the elevated child). The retired PS transport's hard-won lessons
(the stdin no-op, CLIXML stderr, parameter-set S4U inference) are preserved in
DECISIONS 2026-06-25 — consult git history for the scripts themselves.

**Secure invocation contract:**

  - Registration parameters travel as a ``task_com.RegisterParams`` (``repr=False`` —
    the password can never leak through a formatted params object) into
    ``RegisterTaskDefinition``: an in-process BSTR argument. The password appears on
    NO argv, in NO process environment, in NO log, and in NO returned message.
  - The logon type is an **explicit constant chosen by a DECLARED principal kind**
    (plan 0049 S-3): ``task_com.PrincipalKind`` → ``task_com.logon_type_for``, never
    inferred from whether a password happens to be present. ``TASK_LOGON_PASSWORD``
    for both unattended kinds (a managed service account included — measured: with a
    domain ``UserId``, ``TASK_LOGON_SERVICE_ACCOUNT`` is silently dropped from the
    serialized XML) and ``TASK_LOGON_INTERACTIVE_TOKEN`` + Limited for logged-on-only.
    ``TASK_LOGON_S4U`` is deliberately not even defined (no network token → breaks
    SFTP egress; the 2026-06-25 regression class). *run_highest* is honoured by both
    unattended kinds and ignored on the interactive path, which is always Limited.
  - The PRINCIPAL is never substituted (plan 0046 A1). An INTERACTIVE_TOKEN principal
    naming an account other than the one running setup is REFUSED — it used to fall
    back to the current user and return ``(True, "Schedule registered.")``, i.e. a
    wrong principal behind a green banner. A blank password is normalised to ``None``
    inside ``task_com.Principal``, at the single construction point, so it can no
    longer reach ``RegisterTaskDefinition`` as a TASK_LOGON_PASSWORD registration; and
    the unrepresentable kind/account/password combinations are refused by
    ``RegisterParams.__post_init__`` rather than defaulted away.
  - The settings quintet (no catch-up, IgnoreNew, PT2H, both battery flags) is set
    explicitly in ``task_com.apply_definition`` — COM defaults differ on all five — and
    so is ``WakeToRun`` (DSYNC-37), from the caller's declared ``wake_to_run``.
  - Failure messages are the ``task_com`` HRESULT-keyed canonicals
    (``task_com.MSG_ACCESS_DENIED`` / ``MSG_LOGON_FAILURE`` / ``MSG_ACCOUNT_INFO_NOT_SET``
    / ``MSG_NO_LOGON_SESSION`` / ``MSG_NOT_FOUND``, or Windows' own description plus its
    hex status for an unmapped one) — locale-independent, injective, and marker-guarded
    (plan 0047; ``docs/INVARIANTS.md``). ``setup_errors.classify_schedule_error``
    IMPORTS these constants and branches on them by EXACT equality (as it already did for the
    ``windows._MSG_*`` elevation canonicals), so an edit to a canonical here silently moves a
    branch there — mirror it. Only the defensive access-denied fallback still matches by
    substring, and it deliberately shows no code.
  - **Every** ``(False, message)`` return in this module goes through :func:`_fail`, which
    writes ONE anchored log line carrying the verb, the task name, the message and
    ``[HRESULT 0x… | n/a]`` — so a district's ``etl_tool.log`` carries ONE greppable anchor
    per failure, with the status Windows returned and its HRESULT. That is the STATUS, not a
    cause: the hedged cause copy is the classifier's, and for a policy-blocked registration no
    app-side change makes the sync run. The one documented silence is an already-absent task
    on the remove path.

**Self-elevation (Plan 0029 D5; re-targeted at 0041 S1b):** an unattended
registration — either unattended KIND, with or without a password (plan 0049 S-3) —
genuinely requires an elevated caller.
When the process is NOT already elevated, :func:`register_task` runs the operation
behind ONE normal UAC prompt — the elevated child is **DistrictSync itself** in the
dispatch-first ``--elevated-apply`` mode (``src/scheduler/elevated_apply.py``),
executing the SAME ``task_com`` functions as the direct path: the single-source
property the old PS ``_register_body`` text-sharing protected is now structural.
The password crosses the elevation boundary ONLY inside a DPAPI-CurrentUser-sealed
request file (never argv, any env, or a log); a cross-SID (different-admin) consent
fails closed with the ``DSYNC_DIFFERENT_ACCOUNT`` sentinel. Success is CONFIRMED via
:func:`read_schedule` — never assumed from the child's exit code.
:func:`delete_task_elevated` rides the same child. :func:`is_elevated` lets the
wizard tell an un-elevated "Access is denied" (run as administrator) apart from an
elevated one (a credential / batch-logon-right problem).

**Schedule read-back (Plan 0029, D4; COM since 0041):** :func:`read_schedule` returns
the typed frozen :class:`ScheduleReadback`. It is deliberately **tri-state**, now
HRESULT-keyed: the definitive not-found status (``0x80070002``, unwrapped from
``excepinfo`` — the outer ``hresult`` is just ``DISP_E_EXCEPTION``) → ``found=False``;
ANY other failure (access denied — e.g. an elevated-registered task unreadable by a
filtered token — RPC failure, a timed-out bounded worker, pywin32 missing) →
``found=None`` (query itself failed, never "absent"). The pure
``ui_flet.schedule_status`` module maps this to the honest LIVE / MISSING / UNKNOWN
contract — only ``found=False`` may claim "not scheduled".

Usage::

    from src.scheduler.task_com import Principal, PrincipalKind
    from src.scheduler.windows import register_task, read_schedule, delete_task

    ok, msg = register_task(
        task_name="DistrictSync_Daily",
        exe_path=Path("C:/DistrictSync/DistrictSync.exe"),
        sis_type="myedbc",
        input_dir=Path("C:/GDE2Data/input"),
        output_dir=Path("C:/GDE2Data/output"),
        run_time="03:00",
        sftp=True,
        principal=Principal(kind=PrincipalKind.INTERACTIVE_TOKEN),
        wake_to_run=True,
    )
"""

from __future__ import annotations

import contextlib
import getpass
import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

# NOTE (plan 0041 S1b): `subprocess`, `base64`, `re`, `system_binary` and
# `subprocess_no_window_flags` all left this module WITH the PowerShell transport —
# the scheduler spawns no child process at all now (the elevated child is launched by
# elevation.py's ShellExecuteExW, not subprocess). Pinned by the transport-absence
# tests in tests/test_schedulers.py.
from src.scheduler import elevation, schedule_check, task_com
from src.scheduler.elevated_apply import _MSG_OP_BUSY as _CHILD_OP_BUSY
from src.scheduler.elevated_apply import DIFFERENT_ACCOUNT_SENTINEL as _DIFFERENT_ACCOUNT_SENTINEL
from src.scheduler.elevation import ElevationOutcome, ElevationResult
from src.scheduler.messages import SECRET_SENTINEL_PREFIX
from src.scheduler.task_com import Principal, PrincipalKind
from src.utils.validators import (
    validate_run_time,
    validate_sis_type,
    validate_task_name,
)

logger = logging.getLogger(__name__)

# Bounded wait for the elevated child (D5) — never INFINITE. WaitForSingleObject waits
# for the elevated DistrictSync child to finish (the UAC-consent delay happens inside
# ShellExecuteEx, which the OS bounds by its own prompt timeout). A child that hits this bound
# is KILLED and runs no ``finally`` — so the bound must cover the slowest op the child can do,
# not a typical one. The arithmetic, part by part (pinned >= the sum by a test):
#
#   _ELEV_PROVISION_BUDGET_S   120s  the provision op — what this wait alone used to be sized
#                                    for: RegisterTaskDefinition, or a full history.db backup
#                                    on an AV-scanned server
# + schedule_check.TOTAL_BUDGET_S 110s  DSYNC-33's gMSA check after it: two bounded advisory
#                                    reads (2 x 10s) + ONE check deadline (90s) that every
#                                    register/run/poll step respects, with the cleanup delete's
#                                    15s RESERVED inside it
# + _ELEV_MARGIN_S             20s   process start-up, the result write, scheduling jitter
# = 250s. Still bounded; only a HUNG child ever waits this long.
_ELEV_PROVISION_BUDGET_S = 120.0
_ELEV_MARGIN_S = 20.0
_ELEV_TIMEOUT_S = _ELEV_PROVISION_BUDGET_S + schedule_check.TOTAL_BUDGET_S + _ELEV_MARGIN_S

# Elevation outcome message contract (D5) — the canonical, secret-free strings
# register_task returns on the self-elevated register/unregister path. The wizard's
# pure classifier (src/ui_flet/setup_errors.classify_schedule_error) keys off these
# EXACT values, so any change here must be mirrored there (it imports these constants).
_MSG_UAC_DECLINED = "The Windows permission prompt was declined."
# TIMEOUT is only reachable AFTER UAC consent (a runas process handle exists only once the
# user accepts), so the terminated child may have already registered/removed the task. The
# marker is therefore neutral ("timed out"), NEVER "before it was answered / nothing changed"
# — and the register/delete flows resolve it with a read-back before surfacing it.
_MSG_ELEVATION_TIMEOUT = "The elevated schedule change timed out before it finished."
_MSG_ELEVATION_NO_RESULT = "The schedule change could not be confirmed."
_MSG_ELEVATION_REMOVE_UNCONFIRMED = "The schedule removal could not be confirmed."
_MSG_DIFFERENT_ACCOUNT = "The permission prompt ran as a different account."
_MSG_ELEVATION_LAUNCH_FAILED = "Windows could not show the permission prompt."
# DSYNC-119: NOT elevated, and the request could not be DPAPI-sealed for the permission prompt (a remote PowerShell
# or SSH logon has no credentials to seal with). Nothing was launched, so nothing changed; the advice is the ONE
# spelling in ``elevation``.
_MSG_ELEVATED_SHELL_REQUIRED = (
    "This session cannot hand the change to the Windows permission prompt, so nothing was changed. "
    + elevation.ELEVATED_SHELL_ADVICE
)
# DSYNC-119 review 2 (M1): another elevated op holds the lock, so nothing was started; and a DIRECT child that outran
# the wait (it is left to finish, so "unconfirmed" would invite a retry that races it). The ONE spellings live in
# ``elevation``; these names are what ``setup_errors`` keys on by exact equality.
_MSG_OP_BUSY = elevation.OP_BUSY_ADVICE
_MSG_STILL_RUNNING = elevation.STILL_RUNNING_ADVICE

# A PRE-FLIGHT refusal, not an elevation outcome (plan 0046 A1): an explicit run-as
# account that is NOT the account running setup can only be registered WITH its
# password — Windows stores no credential for an interactive-token task. register_task
# used to silently substitute the current user here and return success, so the nightly
# ran under the wrong identity with a green banner over it. Canonical + secret-free
# (it never echoes the account) so setup_errors can key off it by exact equality.
# (B105 is a false positive here, as on main.SFTP_PASSWORD_ENV_VAR: the NAME carries the
# word, the value is user-facing refusal copy and no credential is involved.)
_MSG_ACCOUNT_NEEDS_PASSWORD = (  # nosec B105
    "A password is required to schedule the task for a different account."
)

# Plan 0055 G0, a PRE-FLIGHT refusal like the one above: the program is a PER-USER installed copy
# (``Update.exe`` beside ``current``, in the installing user's own profile), which another account
# cannot read, so a nightly registered for a service account or managed service account against it
# would register and then never start. Refused before any prompt. Names no account and no path.
_MSG_INSTALL_NOT_SHAREABLE = "This copy is installed for one Windows account and cannot run as a different account."

# The sentinel the elevated child writes to its result file when it cannot READ the request
# (the owner-only DACL refuses a DIFFERENT administrator) or when the DPAPI unprotect FAILS
# (a cross-SID / different-admin UAC consent) — fail closed either way. The parent detects it
# BEFORE sanitizing (it deliberately carries the DSYNC_ prefix a normal message never would)
# and maps it to the bounded _MSG_DIFFERENT_ACCOUNT category, on BOTH the register and the
# remove path. IMPORTED from its producer (plan 0047) rather than re-spelled here — a second
# spelling is exactly how the two halves of an IPC contract drift apart.

# An access-denied the ELEVATED CHILD reported — i.e. Windows refused the change AFTER the
# UAC prompt was approved (plan 0047 A2). It exists because `classify_schedule_error`'s
# `elevated` flag is the PARENT process's token, which is False on this path: without its own
# canonical, a UAC-approved child refusal classified as "right-click and Run as administrator"
# — the exact loop SD60 ran on 2026-09-14. Provenance rides the MESSAGE, not the parent's bit.
_MSG_ELEVATED_ACCESS_DENIED = "Windows refused the elevated schedule change."

# Two child-result floors, named so the classifier can decide each one explicitly.
_MSG_CHILD_DETAIL_UNAVAILABLE = "The schedule change failed (error detail unavailable)."
_MSG_CHILD_NO_DETAIL = "The schedule change failed with no detail."

# The direct (non-elevated) delete's bounded-worker timeout — the OUTCOME is unknown.
_MSG_REMOVAL_TIMED_OUT = "The schedule removal timed out."

# --- The ONE failure log line (plan 0047, G2) ---------------------------------
# SD60 (2026-09-14) hit a registration failure, re-ran the app as administrator, hit the
# same failure, and reported "I didn't see anything informative in the log": several
# `(False, msg)` arms logged nothing, and NONE of them logged the HRESULT. `_fail` is the
# single funnel every failure return goes through, so a district's `etl_tool.log` has ONE
# grep anchor — the partner troubleshooting page quotes the "[HRESULT " prefix.
# The trailing `%s` is the OPTIONAL detail suffix (empty on almost every arm), so there is
# still exactly ONE format string to grep for and the no-detail line is byte-identical to
# the pre-detail one. It exists because `com_error_scode` recovers nothing from a non-COM
# exception: on the two generic arms `[HRESULT n/a]` would otherwise be the whole payload,
# strictly LESS than the class name those arms logged before the funnel existed.
_FAIL_LOG_FORMAT = "Failed to %s task '%s': %s [HRESULT %s]%s"
_FAIL_DETAIL_SUFFIX = " (%s)"

# The run-history store's source tag for the nightly scheduled run (Plan 0029, D2c).
# Carried on the registered task's action command line (``--source scheduled``) so the
# store labels the nightly run correctly from day one. Mirrors ``history.store``'s
# ``VALID_SOURCES`` value without importing the store into the scheduler layer.
_SCHEDULED_SOURCE = "scheduled"

# The "PowerShell not found" / "ScheduledTasks module not available" canonical messages,
# the CLIXML decoder and its regexes all RETIRED at plan 0041 S1b with their transport —
# the COM analogue of an unavailable engine is task_com.MSG_COM_UNAVAILABLE (row 10), and
# it is produced HERE (the two ImportError arms) and by the elevated child.

# --- Schedule read-back (D4) --------------------------------------------------
# In-process COM since plan 0041 Slice 1a (src/scheduler/task_com.py) — the DSYNC_FOUND /
# DSYNC_ABSENT stdout protocol and the subprocess timeout retired with the PowerShell
# transport; tri-state classification is HRESULT-keyed at the task_com boundary, and the
# 10s bound lives at task_com.READ_TIMEOUT_S (same budget, same UNKNOWN-on-timeout rule).

# Honest platform note surfaced when read-back is requested off Windows (Linux/macOS
# schedule read-back is out of scope — the pure module renders this as UNKNOWN).
_MSG_NOT_WINDOWS = "Schedule read-back is only available on Windows."


def _fail(
    task_name: str,
    message: str,
    *,
    verb: str,
    scode: int | None = None,
    level: int = logging.ERROR,
    detail: str | None = None,
) -> tuple[bool, str]:
    """Log ONE anchored failure line and return the ``(False, message)`` contract (G2).

    ``verb`` is a REQUIRED keyword (``"register"`` / ``"remove"``): a default would let a
    failed REMOVAL log "Failed to register task", and that line is the one an IT reader is
    told to grep for. ``level`` is ``WARNING`` only for the two *unconfirmed-outcome* arms
    (``_confirm_registration`` / ``_confirm_removal``), where the task may well exist — the
    outcome is UNKNOWN, not failed, and WARNING is the honest level.

    The line carries a verb, the task name, a message and an int. ``_fail`` itself does not
    verify what the message is — that property holds because every call site today passes
    either a ``task_com`` canonical, one of this module's bounded ``_MSG_*`` categories, or a
    ``DSYNC_``-stripped child message (never a password, an account name, argv or an
    environment value). ``task_com``'s guard strips any escape carrying the ``DSYNC_``
    sentinel prefix before it reaches here — that is a MARKER check, not a secret scrubber,
    so it would not catch a bare credential Windows had somehow echoed. The no-secret
    property is upheld at the call sites and by ``task_com``'s stated assumption that Task
    Scheduler's own descriptions never echo a credential; it is not enforced by this
    function.

    ``detail`` is an OPTIONAL, BOUNDED, secret-free diagnostic token appended after the
    code on the SAME line (one failure still means one anchored line). Today its only
    callers are the two generic ``except Exception`` arms, which pass
    ``type(exc).__name__``: ``com_error_scode`` recovers a status from a ``com_error`` but
    nothing at all from, say, a ``TypeError`` raised by a pywin32 shape change, and
    ``[HRESULT n/a]`` alone would be LESS diagnostic than the class name those arms logged
    before this funnel existed. A funnel may add context; it may never net-delete it.
    **Never pass an exception's ``str()``** — that is uncontrolled text which can carry a
    path, an account name or a secret, the very reason messages are canonicalised.

    **The one documented silence:** an already-absent task on the REMOVE path
    (``task_com.MSG_NOT_FOUND``) is the idempotent desired end state, not an incident;
    logging it at ERROR on every Unregister would train a district to ignore the anchor.
    Keeping that rule INSIDE the funnel is what lets the AST guard stay absolute (no
    ``return False,`` anywhere in this module outside this function).
    """
    if not (verb == "remove" and message == task_com.MSG_NOT_FOUND):
        logger.log(
            level,
            _FAIL_LOG_FORMAT,
            verb,
            task_name,
            message,
            task_com.format_hresult(scode),
            _FAIL_DETAIL_SUFFIX % detail if detail else "",
        )
    return False, message


def current_run_as_user() -> str:
    """Resolve the account the scheduled task should run as.

    Returns ``DOMAIN\\user`` from ``%USERDOMAIN%`` / ``%USERNAME%`` when both
    environment variables are present and non-empty, otherwise falls back to
    :func:`getpass.getuser`. This is the interactive user who runs setup — the
    same account whose Windows Credential Manager holds the SFTP password.
    """
    domain = os.environ.get("USERDOMAIN", "")
    username = os.environ.get("USERNAME", "")
    if domain and username:
        return f"{domain}\\{username}"
    return getpass.getuser()


def is_elevated() -> bool:
    """Return True if the current process is running with administrator rights.

    On Windows, queries ``shell32.IsUserAnAdmin()`` (returns non-zero when the
    caller's token has the Administrators group enabled). Any failure — missing
    API, non-Windows ``ctypes.windll``, unexpected error — resolves to ``False``
    (treat unknown as "not elevated"). Off Windows there is no equivalent admin
    concept here, so it always returns ``False``.

    Used by the Setup Wizard to distinguish an *un*-elevated "Access is denied"
    (→ tell the user to run as administrator) from an elevated one (→ a
    credential / batch-logon-right problem, not an elevation problem), so the
    wizard stops sending an already-elevated admin in circles.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


def in_administrators_group() -> bool | None:
    """Whether this Windows ACCOUNT is a member of the local Administrators group, elevated or not (DSYNC-118).

    Not :func:`is_elevated`: that asks whether THIS process holds the group ENABLED, which is ``False`` for an
    administrator under UAC's filtered token, the very account the one-time grant window is for. Here the question is
    membership, read from this process's own token groups: Windows puts Administrators in the token of every member,
    enabled when elevated and deny-only when filtered, and leaves it out entirely for a standard user.

    ``True`` a member · ``False`` PROVABLY not one · ``None`` cannot tell (off Windows, or any failure). A caller that
    hides something on ``False`` must keep it on ``None``: the answer fails open.
    """
    if sys.platform != "win32":
        return None
    try:
        from src.scheduler.batch_right import SID_ADMINISTRATORS

        return SID_ADMINISTRATORS in _token_group_sids()
    except Exception:  # noqa: BLE001 - "cannot tell" is the answer for any failure, never "not a member"
        return None


def _token_group_sids() -> frozenset[str]:  # pragma: no cover - Windows-only token read
    """The SID strings of this process token's groups (every attribute, deny-only included). Raises on failure."""
    import win32api  # noqa: PLC0415 - lazy: Windows-only
    import win32security  # noqa: PLC0415 - lazy: Windows-only

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        groups = win32security.GetTokenInformation(token, win32security.TokenGroups)
    finally:
        token.Close()
    return frozenset(str(win32security.ConvertSidToStringSid(sid)) for sid, _attributes in groups)


def module_prefix(exe_path: Path) -> str:
    """``"-m src.main "`` when ``exe_path`` is a Python interpreter (a source run), else ``""``.

    The ONE spelling of how DistrictSync invokes itself: the elevated child's command line,
    the nightly's action and (DSYNC-33) the schedule-check task's action all need it, and a
    check task built with a different rule from the nightly's would prove nothing about it.
    """
    # PureWindowsPath: the path is a Windows one even when the tests run on POSIX CI.
    return "-m src.main " if PureWindowsPath(exe_path).name.lower().startswith("python") else ""


def quote_arg(value: str) -> str:
    """One argument, double-quoted so ``CommandLineToArgvW`` gives back exactly ``value`` (DSYNC-116 review H1).

    A backslash is literal unless quotes follow it, so only the backslashes that run into a quote (an embedded one, or
    the closing one) are doubled: ``D:\\`` becomes ``"D:\\\\"``, not ``"D:\\"``, whose closing quote Windows would read
    as a literal quote. An ordinary path is unchanged: ``"C:\\GDE\\in"``. :func:`split_command_line` is the inverse.
    """
    out: list[str] = []
    backslashes = 0
    for char in value:
        if char == "\\":
            backslashes += 1
            continue
        if char == '"':
            out.append("\\" * (2 * backslashes + 1) + '"')
        else:
            out.append("\\" * backslashes + char)
        backslashes = 0
    out.append("\\" * (2 * backslashes))
    return '"' + "".join(out) + '"'


def split_command_line(text: str) -> list[str]:
    """Split a task's ``Arguments`` the way the started program sees them: ``CommandLineToArgvW``'s rules.

    ``2n`` backslashes before a quote are ``n`` backslashes and the quote opens or closes a quoted run; ``2n+1`` are
    ``n`` and a literal quote; inside quotes ``""`` is a literal quote that also ends the quoted run; a backslash
    anywhere else is literal (a UNC ``\\\\srv`` stays as it is). POSIX ``shlex`` is NOT this. Compared with the real
    ``CommandLineToArgvW`` by a Windows-only test. An unclosed quote reads to the end, as Windows reads it (the program the task starts sees exactly this).
    """
    args: list[str] = []
    current: list[str] = []
    in_arg = quoted = False
    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char == "\\":
            j = i
            while j < n and text[j] == "\\":
                j += 1
            count = j - i
            in_arg = True
            if j < n and text[j] == '"':
                current.append("\\" * (count // 2))
                if count % 2:
                    current.append('"')
                    j += 1
            else:
                current.append("\\" * count)
            i = j
            continue
        if char == '"':
            if quoted and i + 1 < n and text[i + 1] == '"':
                # Inside quotes, ``""`` is a literal quote AND ends the quoted run (measured against the real API).
                current.append('"')
                quoted = False
                i += 2
                in_arg = True
                continue
            quoted = not quoted
            in_arg = True
        elif char in " \t" and not quoted:
            if in_arg:
                args.append("".join(current))
                current, in_arg = [], False
        else:
            current.append(char)
            in_arg = True
        i += 1
    if in_arg:
        args.append("".join(current))
    return args


def _build_action_args(
    exe_path: Path,
    sis_type: str,
    input_dir: Path,
    output_dir: Path,
    sftp: bool,
) -> tuple[str, Path]:
    """Resolve the action command line + working directory for the two modes.

    Returns ``(arguments, working_dir)``:

      - Python interpreter (dev / source install): ``arguments`` is
        ``-m src.main --sis X --input "Y" --output "Z" [--sftp]`` and
        ``working_dir`` is the project root — so Python finds the ``src``
        package. Without ``-m`` Python would treat ``--sis`` as a script path
        and fail with 0x80070002.
      - Frozen PyInstaller binary (e.g. DistrictSync.exe): ``arguments`` omits
        ``-m src.main`` and ``working_dir`` is the exe's parent directory.

    Paths are wrapped in quotes inside the single ``arguments`` string so a
    space-bearing district path survives as one token; the string is passed to
    PowerShell via the ``DSYNC_ARGS`` env var (never interpolated into the
    script body).
    """
    is_python = exe_path.name.lower().startswith("python")

    if is_python:
        # Project root = two levels up from src/scheduler/windows.py
        working_dir = Path(__file__).resolve().parents[2]
        arg_parts = [
            "-m",
            "src.main",
            "--sis",
            sis_type,
            "--input",
            quote_arg(str(input_dir)),
            "--output",
            quote_arg(str(output_dir)),
        ]
    else:
        working_dir = exe_path.parent
        arg_parts = [
            "--sis",
            sis_type,
            "--input",
            quote_arg(str(input_dir)),
            "--output",
            quote_arg(str(output_dir)),
        ]
    if sftp:
        arg_parts.append("--sftp")
    # Tag the run as SCHEDULED so the run-history store labels the nightly run correctly
    # from its first day (Plan 0029, D2c). The ScheduledTasks module has no per-action
    # environment field (only a cmd wrapper could set a runtime env var, which would
    # change the action's Execute off the exe); carrying the source on the action's
    # command line here — the single action builder — is the minimal, exe-path-preserving
    # way. ``run_pipeline`` resolves ``--source`` ahead of the ``DSYNC_SOURCE`` env fallback.
    arg_parts += ["--source", _SCHEDULED_SOURCE]
    return " ".join(arg_parts), working_dir


def register_task(
    task_name: str,
    exe_path: Path,
    sis_type: str,
    input_dir: Path,
    output_dir: Path,
    run_time: str,
    sftp: bool = False,
    *,
    principal: Principal,
    run_highest: bool = True,
    wake_to_run: bool,
) -> tuple[bool, str]:
    """Create or replace a Windows scheduled task — in-process COM (plan 0041 S1b).

    The retired transport handed a fixed PowerShell script to ``powershell.exe
    -EncodedCommand``; registration now drives ``task_com.register_task_definition``
    directly (the SAME function the elevated child runs — single source, structurally).
    The password is an in-process argument to ``RegisterTaskDefinition``: never argv,
    never any process environment, never logged, never in the returned message.

    Args:
        task_name: Name displayed in Task Scheduler (e.g. "DistrictSync_Daily").
        exe_path:  Absolute path to DistrictSync.exe *or* the python.exe
                   interpreter when running from source.
        sis_type:  SIS config identifier (e.g. "myedbc").
        input_dir: Directory containing GDE source files.
        output_dir: Directory to write CSV files.
        run_time:  Daily run time in "HH:MM" 24-hour format.
        sftp:      If True, appends ``--sftp`` flag to the task command.
        principal: WHO the task runs as, **declared** — a
                   :class:`task_com.Principal` carrying its kind, account and (only
                   where one belongs) password. REQUIRED and undefaulted: it replaced
                   the ``run_as_user`` / ``run_as_password`` pair whose combination
                   used to *imply* the logon type, and a default would substitute a
                   security principal (plan 0049 S-3). ``user=""`` means the
                   signed-in account, and each kind is validated by its OWN
                   validator — ``validate_run_as_user`` for a password logon,
                   ``validate_gmsa_account`` for a managed service account. An
                   INTERACTIVE_TOKEN principal naming a DIFFERENT account is REFUSED
                   with ``_MSG_ACCOUNT_NEEDS_PASSWORD`` and nothing is registered; it
                   is never silently replaced by the current user (plan 0046 A1).
                   A MANAGED_SERVICE_ACCOUNT principal carries no password by
                   construction and is therefore never refused for lacking one — the
                   directory holds that credential.
        run_highest: When True and the kind honours it (both unattended kinds), run
                   with highest privileges (``TASK_RUNLEVEL_HIGHEST``). Ignored on
                   the interactive-token path, which is always Limited.
        wake_to_run: Whether Windows wakes a sleeping or hibernating computer to run the
                   task (``Settings.WakeToRun``, DSYNC-37). REQUIRED and undefaulted: it
                   is the admin's choice on the Setup screen, honoured on every
                   principal kind and on both the direct and the elevated path.

    Returns:
        (success, message). Failure messages are the ``task_com`` canonical
        constants (``MSG_ACCESS_DENIED`` / ``MSG_LOGON_FAILURE`` /
        ``MSG_ACCOUNT_INFO_NOT_SET`` / ``MSG_NO_LOGON_SESSION`` /
        ``MSG_COM_UNAVAILABLE`` / ``MSG_OPERATION_FAILED``), this module's own
        ``_MSG_*`` elevation categories, a ``DSYNC_``-stripped child message off the
        elevated path (an ``elevated_apply.CHILD_REFUSALS`` refusal or a child-side
        ``task_com`` canonical), or Windows' own description plus its hex status for
        an unmapped one. The wizard classifier
        (``setup_errors.classify_schedule_error``) keys on this module's own
        ``_MSG_*`` elevation categories AND on the ``task_com`` canonicals above by
        exact equality — it imports both families, so a re-worded canonical moves a
        branch there; an unmapped message still reaches its details clause. **Every**
        failure return also writes the :func:`_fail` log line. A
        registration that TIMES OUT resolves through :func:`_confirm_registration`
        (the worker cannot be cancelled and may still complete — a bare "failed"
        over a task that now exists would be a lie; row 14).
    """
    # Validate all user-supplied values before touching the OS.
    task_name = validate_task_name(task_name)
    sis_type = validate_sis_type(sis_type)
    validate_run_time(run_time)

    # ``Principal`` normalised ``""`` to ``None`` at construction — ONE spelling of "no
    # password" (R2), now structural. ``windows`` used to read ``""`` as *absent* (``bool``)
    # while ``task_com.apply_definition`` read it as *present* (``is not None``), so a blank
    # string registered TASK_LOGON_PASSWORD with a blank credential.
    kind = principal.kind
    run_as_password = principal.password
    requested = principal.user.strip()
    current = current_run_as_user()

    # Plan 0055 G0: the Setup gate (``INSTALL_NOT_SHAREABLE``) normally refuses this first; this is the
    # engine floor for every other caller. It is decided BEFORE the per-kind branch, in the gate's own
    # order, so a foreign logged-on-only request is not first told to supply a password that cannot
    # help, and BEFORE the elevation prompt. The signed-in account (either logon type) is never
    # refused: it can read its own profile.
    foreign = kind is PrincipalKind.MANAGED_SERVICE_ACCOUNT or (
        bool(requested) and requested.casefold() != current.casefold()
    )
    if foreign and task_com.runs_from_per_user_install(str(exe_path)):
        return _fail(task_name, _MSG_INSTALL_NOT_SHAREABLE, verb="register")

    # One branch per KIND, and each account goes through its OWN validator. The shapes are
    # mutually exclusive by construction (``Principal`` refuses a ``$``-suffixed password
    # account and an unsuffixed managed service account), so this is a dispatch, not a guess.
    if kind is PrincipalKind.MANAGED_SERVICE_ACCOUNT:
        # The directory holds this credential, so there is no "requires its password"
        # refusal to make here — and ``_MSG_ACCOUNT_NEEDS_PASSWORD`` would be the wrong
        # instruction, sending an admin to find a password that does not exist. No blank
        # fallback either: "the signed-in account" is never a managed service account.
        user = task_com.validate_principal_account(kind, requested)
    elif kind is PrincipalKind.PASSWORD:
        # Unattended, any account, WITH its password — the current account included, whose
        # machine-derived fallback is validated on this branch exactly as it was before.
        user = task_com.validate_principal_account(kind, requested or current)
    elif requested and requested.casefold() != current.casefold():
        # A DIFFERENT account than the one running setup, logged-on-only. Caller input, so it
        # is ALWAYS validated — and it can only be registered WITH its password: Windows
        # stores no credential for an interactive-token task, so "this other account,
        # logged-on-only" is not a thing Windows can do. We REFUSE rather than substitute the
        # current user, which is what this function used to do while returning
        # (True, "Schedule registered.") — a misregistered principal reported as success
        # (A1/R1). ``RegisterParams.__post_init__`` is the structural floor under this line.
        user = task_com.validate_principal_account(kind, requested)
        return _fail(task_name, _MSG_ACCOUNT_NEEDS_PASSWORD, verb="register")
    else:
        # Logged-on-only, the signed-in account. The machine-derived account is deliberately
        # NOT validated: a legitimate local account can contain a space (``PC\John Smith``),
        # which the regex rejects, and that district must keep registering as it does today.
        user = current

    arguments, working_dir = _build_action_args(exe_path, sis_type, input_dir, output_dir, sftp)

    # Self-elevation (D5): an UNATTENDED registration genuinely requires an elevated caller.
    # When we are NOT already elevated, run the registration behind ONE normal UAC prompt —
    # the child is DistrictSync itself in --elevated-apply mode since S1b — while the app
    # itself stays non-admin. The predicate is the KIND, not the presence of a password
    # (plan 0049 S-3): a managed service account is unattended and carries none, so keying
    # on the password would have sent it down the direct path to a certain access-denied.
    if kind is not PrincipalKind.INTERACTIVE_TOKEN and sys.platform == "win32" and not is_elevated():
        return _register_elevated(
            task_name=task_name,
            user=user,
            kind=kind,
            run_time=run_time,
            exe_path=exe_path,
            arguments=arguments,
            working_dir=working_dir,
            run_as_password=run_as_password,
            run_highest=run_highest,
            wake_to_run=wake_to_run,
        )

    logger.info(f"Registering Windows scheduled task: {task_name} at {run_time}")
    params = task_com.RegisterParams(
        task_name=task_name,
        exe=str(exe_path),
        arguments=arguments,
        working_dir=str(working_dir),
        run_time=run_time,
        user=user,
        password=run_as_password,
        kind=kind,
        run_highest=run_highest,
        wake_to_run=wake_to_run,
    )
    try:
        task_com.bounded(
            lambda: task_com.register_task_definition(params),
            timeout_s=task_com.REGISTER_TIMEOUT_S,
            label="register",
        )
    except task_com.BoundedTimeout:
        # The worker may still complete after the bound — the verdict comes from the
        # real task, with the hedged elevation-timeout copy (same classifier branch).
        return _confirm_registration(
            task_name,
            on_unconfirmed=_MSG_ELEVATION_TIMEOUT,
            path_label="Registration",
            requested_user=user,
            requested_kind=kind,
        )
    except ImportError:
        return _fail(task_name, task_com.MSG_COM_UNAVAILABLE, verb="register")
    except task_com.TaskComError as exc:
        # Canonical, secret-free text (task_com never formats argv/env/password into
        # messages) — surfaced as-is so the wizard classifier matches its known strings.
        return _fail(task_name, exc.message, verb="register", scode=exc.scode)
    except Exception as exc:  # noqa: BLE001 - (ok, message) contract: classify, never propagate
        # A com_error raised at APARTMENT ENTRY (the Task Scheduler service stopped) never
        # became a TaskComError, so this arm used to discard its status and log only the
        # exception's class name, at WARNING. `com_error_scode` recovers the real HRESULT —
        # and `detail` KEEPS the class name, which is the whole payload when the exception
        # is not a com_error at all (a pywin32 shape change raising TypeError).
        return _fail(
            task_name,
            task_com.MSG_OPERATION_FAILED,
            verb="register",
            scode=task_com.com_error_scode(exc),
            detail=type(exc).__name__,
        )

    logger.info(f"Task '{task_name}' registered successfully")
    return True, "Schedule registered."


def delete_task(task_name: str) -> tuple[bool, str]:
    """Remove a scheduled task by name. Never raises — ``(success, message)``.

    **In-process COM since plan 0041 Slice 1a** (``Folder.DeleteTask``), retiring the
    last ``schtasks.exe`` call — after which ``schtasks.exe`` left the ``system_binary``
    allowlist entirely. Two message contracts are LOAD-BEARING and pinned:

    - an already-absent task (``0x80070002``) returns ``task_com.MSG_NOT_FOUND`` — its
      ``messages.ABSENT_TASK_MARKERS`` token keeps
      ``schedule_status.interpret_unregister`` idempotent-success-shaped, exactly as the
      schtasks stderr did. It is also the ONE failure :func:`_fail` does not log: that
      end state is the desired one, not an incident;
    - access denied returns ``task_com.MSG_ACCESS_DENIED`` — the
      ``messages.ACCESS_DENIED_MARKERS`` token the ``WindowsTaskScheduler.delete``
      adapter's elevated-retry predicate matches (contract row 13). Mapped by HRESULT,
      never by locale text — and since plan 0047 an UNMAPPED code whose Windows
      description merely *mentions* access denial no longer fires that retry, because
      ``task_com`` guards the description against markers it does not own.
    """
    task_name = validate_task_name(task_name)
    try:
        task_com.bounded(
            lambda: task_com.delete_task_by_name(task_name),
            timeout_s=task_com.DELETE_TIMEOUT_S,
            label="delete",
        )
    except task_com.BoundedTimeout:
        # The worker may still complete — resolve the ambiguity by reading back, the
        # same honesty rule the elevated path has always applied.
        return _confirm_removal(task_name, on_unconfirmed=_MSG_REMOVAL_TIMED_OUT, path_label="Removal")
    except ImportError:
        return _fail(task_name, task_com.MSG_COM_UNAVAILABLE, verb="remove")
    except task_com.TaskComError as exc:
        # `_fail` stays SILENT for MSG_NOT_FOUND: an already-absent task is the idempotent
        # desired end state, not an incident (the rule lives in the funnel, not here).
        return _fail(task_name, exc.message, verb="remove", scode=exc.scode)
    except Exception as exc:  # noqa: BLE001 - (ok, message) contract: classify, don't propagate
        # `detail` for the same reason as the register twin: a non-COM exception has no
        # status to recover, and its class name is then the only diagnostic there is.
        return _fail(
            task_name,
            task_com.MSG_OPERATION_FAILED,
            verb="remove",
            scode=task_com.com_error_scode(exc),
            detail=type(exc).__name__,
        )
    return True, "The scheduled task was removed."


# --- Per-operation elevation (D5) --------------------------------------------
# When the app is NOT already elevated, an unattended register (stored-password /
# RunLevel Highest) — and deleting an elevated-registered task — self-elevate behind
# ONE UAC prompt via src/scheduler/elevation.py. The register path carries the Windows
# password ONLY inside a DPAPI-CurrentUser-sealed request file (never argv / the parent
# env / logs); the elevated child FAILS CLOSED on a cross-SID unprotect. Success is
# CONFIRMED by reading the real task back (read_schedule) — never assumed from an exit code.


def _run_elevated_child(req_path: Path, res_path: Path, *, timeout_s: float = _ELEV_TIMEOUT_S) -> ElevationOutcome:
    """Launch OUR OWN exe elevated in ``--elevated-apply`` mode (S1b — no PowerShell child).

    The child is ``sys.executable``: the frozen DistrictSync.exe in production, the Python
    interpreter (+ ``-m src.main``) in dev. Its argv carries ONLY the mode flag and the two
    handshake paths — the payload (password included) rides the DPAPI-sealed request file,
    exactly as before; the child runs ``src/scheduler/elevated_apply`` (dispatch-first,
    minimal, fail-closed) which calls the SAME ``task_com`` functions as the direct path.

    Dev-mode note: ``-m src.main`` needs the project root as cwd; ShellExecuteEx inherits
    the parent's cwd, which IS the project root when developing. The frozen exe (the only
    shape districts run) has no cwd dependency.
    """
    exe = Path(sys.executable)
    params = f'{module_prefix(exe)}--elevated-apply "{req_path}" "{res_path}"'
    return elevation.run_elevated(str(exe), params, timeout_s=timeout_s)


def run_elevated_child(req_path: Path, res_path: Path, *, timeout_s: float | None = None) -> ElevationOutcome:
    """Public face of :func:`_run_elevated_child`, for the non-schedule elevated ops.

    Plan 0049 S-1b-ii.2's grant window runs `grant_current_user` behind the same single UAC
    prompt and the same DPAPI handshake, but it is not a schedule change and does not belong
    in this module — it lives in ``src/scheduler/provision_session.py``. Delegating (rather
    than that module re-deriving ``sys.executable`` + the ``-m src.main`` dev prefix) keeps
    ONE spelling of how this app launches itself elevated.

    ``timeout_s`` (DSYNC-116) is for an op whose bounded steps outlast the schedule budget (``--migrate --apply``'s
    probe, delete, register and put-back); ``None`` keeps :data:`_ELEV_TIMEOUT_S`.
    """
    if timeout_s is None:
        return _run_elevated_child(req_path, res_path)
    return _run_elevated_child(req_path, res_path, timeout_s=timeout_s)


@dataclass(frozen=True)
class ElevatedRun:
    """What one elevated op came back with, on EITHER path (DSYNC-119).

    ``outcome`` is the bounded :class:`ElevationOutcome` every caller already maps; ``result`` is the child's
    ``{ok, message, ...}`` dict (``None`` = no readable result, exactly what ``read_result`` returns). ``direct``
    says which path ran; callers branch on it ONLY for a ``TIMEOUT`` (review 2, M1): the UAC child was terminated
    (unconfirmed), the direct child was left to finish (still running). ``broke_away`` is ``False`` only when the
    direct child had to stay in the session's job (M2).
    """

    outcome: ElevationOutcome
    result: dict[str, object] | None = None
    direct: bool = False
    broke_away: bool = True


#: Review 2 (M2): set when a direct child had to stay in the session's job; the command line prints the notice once.
_in_job_pending = False


def _remember_in_job() -> None:
    global _in_job_pending
    _in_job_pending = True


def take_in_job_notice() -> str | None:
    """The keep-the-session-open line, ONCE, if a direct child since the last call had to stay in the job (M2).

    A run-scoped note rather than a field threaded through every caller's return type: the four elevating commands
    (``--machine-setup``, ``--schedule-register``, ``--schedule-remove``, ``--migrate --apply``) print it after their
    own result, from ``main._print_in_job_notice``.
    """
    global _in_job_pending
    pending, _in_job_pending = _in_job_pending, False
    return elevation.IN_JOB_NOTICE if pending else None


def runs_ops_directly() -> bool:
    """Whether elevated ops run in a DIRECT child, with no prompt (DSYNC-119): the user started DistrictSync elevated.

    The app never elevates itself by default; this only USES elevation the user already has (an elevated prompt,
    or remote PowerShell / SSH as an administrator, where the DPAPI seal of a UAC request cannot even be made).
    A separate name from :func:`is_elevated` so the test suite can pin every test to the UAC path (an elevated CI
    runner must never spawn a real elevated child) without changing what ``is_elevated`` itself reports.
    """
    return is_elevated()


def skips_profile_housekeeping() -> bool:
    """Whether an entry point skips the preamble's user-file housekeeping (DSYNC-119 review F3): the session is elevated.

    The CLI (``main._cli``) and the window (``launcher.main``) migrate a legacy ``~/.districtsync`` profile and sweep
    stale handshake files: best-effort file work in user-writable places, which ``--elevated-apply`` is dispatched
    above precisely so an elevated token never does it. A session the USER started elevated skips both too; the next
    unelevated start does them. The log sink is kept (it writes only the log). Its own name, like
    :func:`runs_ops_directly`, so the suite pins it without changing :func:`is_elevated`.
    """
    return is_elevated()


def direct_child_argv() -> list[str]:
    """The direct child's command line as a LIST (DSYNC-119): the same ``--elevated-apply`` entry, reading stdin.

    The same exe and ``-m src.main`` rule as :func:`_run_elevated_child` (:func:`module_prefix`), and nothing secret:
    the payload rides the child's stdin.
    """
    from src.scheduler.elevated_apply import STDIN_REQUEST

    exe = Path(sys.executable)
    return [str(exe), *module_prefix(exe).split(), "--elevated-apply", STDIN_REQUEST]


def run_elevated_op(payload: dict[str, object], *, timeout_s: float | None = None) -> ElevatedRun:
    """THE seam that decides "direct child vs UAC child" for every elevated op (DSYNC-119).

    * **Already elevated** → :func:`src.scheduler.elevation.run_detached`: the SAME ``--elevated-apply`` child (the
      same ``_dispatch``, re-validation, refusals and floor), started directly by ``CreateProcess`` rather than behind
      a prompt, detached from the console, the Ctrl+C group and the job, so a dropped WinRM / SSH session, Ctrl+C or a
      closed window cannot stop it halfway (the in-process design the review refuted could). The payload goes over
      the child's stdin (no DPAPI, no handshake file), the sanitized result comes back on its stdout, and a timeout
      leaves the child to finish (``TIMEOUT``; each caller confirms by reading back).
    * **Not elevated** → the UAC child, unchanged: seal the request, launch ``--elevated-apply`` behind ONE prompt,
      read the result. A seal that fails with the network-logon class (``elevation.SealUnavailable``) is
      ``SEAL_UNAVAILABLE``, never launched. Any other handshake failure still RAISES ``OSError`` /
      ``RuntimeError`` / ``ValueError``, which every caller already catches as "could not start".

    **One op at a time (review 2, M1).** Before anything is sealed, prompted or spawned, a held
    ``elevation.OP_MUTEX_NAME`` (another op's child is still running) is ``BUSY``, and a child that itself found the
    mutex held (the two checks can race) comes back ``BUSY`` too; every caller says "wait, then check again".

    ``timeout_s`` ``None`` keeps :data:`_ELEV_TIMEOUT_S`, on both paths. The handshake files are always cleaned up here.
    """
    if elevation.op_in_progress():
        logger.warning("Another DistrictSync change is still running; this one was not started.")
        return ElevatedRun(ElevationOutcome(ElevationResult.BUSY), direct=runs_ops_directly())
    run = _run_elevated_op(payload, timeout_s=timeout_s)
    if run.result is not None and run.result.get("ok") is False and run.result.get("message") == _CHILD_OP_BUSY:
        logger.warning("Another DistrictSync change was still running; this one did not start.")
        return ElevatedRun(ElevationOutcome(ElevationResult.BUSY), direct=run.direct, broke_away=run.broke_away)
    return run


def _run_elevated_op(payload: dict[str, object], *, timeout_s: float | None) -> ElevatedRun:
    budget = _ELEV_TIMEOUT_S if timeout_s is None else timeout_s
    if runs_ops_directly():
        logger.info("This session is already elevated; making the change in a separate process (no permission prompt).")
        detached = elevation.run_detached(direct_child_argv(), json.dumps(payload).encode("utf-8"), timeout_s=budget)
        started = detached.outcome.result is not ElevationResult.LAUNCH_FAILED
        if started and not detached.broke_away:
            _remember_in_job()
        if detached.outcome.result is not ElevationResult.COMPLETED:
            return ElevatedRun(detached.outcome, direct=True, broke_away=detached.broke_away)
        return ElevatedRun(
            detached.outcome, elevation.parse_result(detached.output), direct=True, broke_away=detached.broke_away
        )

    req_path: Path | None = None
    res_path: Path | None = None
    try:
        try:
            req_path = elevation.write_request(payload)
        except elevation.SealUnavailable:
            logger.error(
                "The change could not be prepared for the permission prompt in this Windows session "
                "(remote PowerShell or SSH?); run DistrictSync from an elevated session."
            )
            return ElevatedRun(ElevationOutcome(ElevationResult.SEAL_UNAVAILABLE))
        res_path = req_path.with_suffix(".res")
        if timeout_s is None:
            outcome = run_elevated_child(req_path, res_path)
        else:
            outcome = run_elevated_child(req_path, res_path, timeout_s=timeout_s)
        if outcome.result is not ElevationResult.COMPLETED:
            return ElevatedRun(outcome)
        return ElevatedRun(outcome, elevation.read_result(res_path))
    finally:
        _cleanup_handshake(req_path, res_path)


def _timeout_message(run: ElevatedRun, *, uac: str) -> str:
    """What an unconfirmed TIMEOUT says (review 2, M1): the direct child is still running, the UAC child was stopped."""
    return _MSG_STILL_RUNNING if run.direct else uac


def _map_pre_consent_failure(outcome: ElevationOutcome) -> str | None:
    """Map a DECLINED / LAUNCH_FAILED / SEAL_UNAVAILABLE / BUSY outcome to its canonical message, else None.

    Deliberately does NOT handle TIMEOUT: a timeout is only reachable AFTER UAC consent, so
    the child (terminated on the UAC path, left to finish on the direct path, DSYNC-119) may already have
    registered/removed the task — the register/delete
    flows resolve TIMEOUT (and COMPLETED) with a read-back rather than assert failure.
    """
    if outcome.result is ElevationResult.DECLINED:
        return _MSG_UAC_DECLINED
    if outcome.result is ElevationResult.LAUNCH_FAILED:
        return _MSG_ELEVATION_LAUNCH_FAILED
    if outcome.result is ElevationResult.SEAL_UNAVAILABLE:
        return _MSG_ELEVATED_SHELL_REQUIRED
    if outcome.result is ElevationResult.BUSY:
        return _MSG_OP_BUSY
    return None


def _sanitize_child_message(message: str) -> str:
    """``DSYNC_``-strip a child result message before it can surface (defense-in-depth).

    The child's messages are ``task_com`` canonicals or the fixed refusal strings — none
    carries a ``DSYNC_`` token, so one appearing means something unexpected leaked into
    the result and it collapses to a safe generic line rather than surface. (The CLIXML
    decoding step retired with the PowerShell child at S1b.) The password VALUE never
    reaches the result by construction; this guards even a sentinel/name leaking.
    """
    cleaned = (message or "").strip()
    # Case-INSENSITIVE on purpose (plan 0047 Stage 7 security finding): a lowercased leak
    # must collapse exactly like the canonical-cased one. Deliberately NOT
    # `messages.carries_foreign_marker` — that guard is case-insensitive too, but it also
    # fires on `task_com.MSG_ACCESS_DENIED` (which does not carry this prefix at all; the
    # guard's ANY-marker sweep is broader than this one prefix), which would collapse a
    # legitimate child-reported access-denied canonical into the no-detail floor and destroy
    # the message the elevated path depends on. Keep this check narrow and local.
    if SECRET_SENTINEL_PREFIX.lower() in cleaned.lower():
        return _MSG_CHILD_DETAIL_UNAVAILABLE
    return cleaned or _MSG_CHILD_NO_DETAIL


def _cleanup_handshake(*handshake_paths: Path | None) -> None:
    """Best-effort delete of the request/result handshake files (sweep_orphans is the backstop).

    ``None`` paths (a handshake that failed to materialize before an early error) are
    skipped — the caller passes its ``req_path``/``res_path`` sentinels straight through.
    """
    for path in handshake_paths:
        if path is None:
            continue
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def _warn_on_principal_mismatch(
    task_name: str,
    readback: ScheduleReadback,
    *,
    requested_user: str,
    requested_kind: PrincipalKind,
) -> None:
    """WARN when a confirmed task does not read back as the principal we asked for.

    **Fail-open by construction** (plan 0049 S-3.5): it logs and returns, and no caller reads
    a value from it. The registration is already confirmed by the time this runs; a
    disagreement here is evidence for a support case, never a verdict. Two spellings of one
    account are common and legitimate — ``CORP\\svc`` vs the same account's UPN vs a raw SID
    vs the ``$``-suffixed forms — so anything this cannot normalise is silence, not an alarm.
    That is the only safe direction: read-back is a SECOND source of a fact
    ``schedule_run_as_user`` already records, and a second source that can veto the first
    would make a naming convention we have not measured into a broken nightly.

    Neither line names an account. They are ordinary log lines in a district's
    ``etl_tool.log``, the account is PII-adjacent, and the house rule (``_fail``,
    ``_MSG_ACCOUNT_NEEDS_PASSWORD``) is that scheduler lines carry statuses and codes, not
    identities. The logon types ARE named: they are small integers, and "which of the three
    kinds did Windows actually store?" is the whole diagnostic value.
    """
    read_account = (readback.run_as or "").strip()
    if read_account and requested_user.strip() and read_account.casefold() != requested_user.strip().casefold():
        logger.warning("Scheduled task '%s' reads back under a different account than the one requested.", task_name)
    expected_logon = task_com.logon_type_for(requested_kind)
    if readback.logon_type is not None and readback.logon_type != expected_logon:
        logger.warning(
            "Scheduled task '%s' reads back with logon type %s; %s was requested.",
            task_name,
            readback.logon_type,
            expected_logon,
        )


def _confirm_registration(
    task_name: str,
    *,
    on_unconfirmed: str,
    path_label: str,
    requested_user: str,
    requested_kind: PrincipalKind,
) -> tuple[bool, str]:
    """Confirm a registration against the REAL task; unconfirmed → ``(False, on_unconfirmed)``.

    Success (exit code / child ``ok`` / a long-running TIMEOUT) is only ever asserted when
    ``read_schedule`` reports ``found=True``. An elevated-registered task a filtered token
    can't read yields ``found=None`` → honestly unconfirmed, never a false green.

    ``path_label`` ("Registration" / "Elevated registration") is REQUIRED: this function
    serves BOTH the direct bounded-timeout path and the elevated path, and the phase line
    used to say "Elevated registration" on both — sending a reader hunting a UAC prompt
    that never happened. The anchored ``_fail`` line is written BESIDE that phase line: the
    phase (pre-consent / post-consent / unconfirmed) is context ``_FAIL_LOG_FORMAT`` does
    not carry, and the funnel ADDS a line, it never deletes context.

    ``requested_user`` / ``requested_kind`` are REQUIRED for the same reason ``path_label``
    is: this is the ONE place every register path reads the real task back, so it is the one
    place that can compare what Windows stored against what was asked for, and a defaulted
    kind would quietly compare against the wrong logon type. They feed
    :func:`_warn_on_principal_mismatch` and nothing else — they cannot change the verdict.
    """
    readback = read_schedule(task_name)
    if readback.found is True:
        logger.info("Scheduled task '%s' registered and confirmed via read-back.", task_name)
        _warn_on_principal_mismatch(task_name, readback, requested_user=requested_user, requested_kind=requested_kind)
        return True, "Schedule registered and confirmed."
    logger.warning("%s of '%s' could not be confirmed via read-back.", path_label, task_name)
    # WARNING, not ERROR: the task may well exist — the OUTCOME is unknown, not failed.
    return _fail(task_name, on_unconfirmed, verb="register", level=logging.WARNING)


def _confirm_removal(task_name: str, *, on_unconfirmed: str, path_label: str) -> tuple[bool, str]:
    """Confirm a removal against the REAL task; only ``found=False`` is a confirmed removal.

    ``found=True`` (still there) or ``found=None`` (unreadable) → ``(False, on_unconfirmed)`` —
    the flow must not assert the schedule was removed when it couldn't be confirmed.

    Reached from the DIRECT delete's bounded timeout as well as from both elevated arms, so
    the anchored line is written with ``verb="remove"`` (R2-1: a removal must never log
    "Failed to register task"). ``path_label`` ("Removal" / "Elevated removal") is REQUIRED
    for the same reason it is on :func:`_confirm_registration`: the bespoke phase line said
    "Elevated removal" on EVERY path, including the direct bounded timeout, sending a reader
    hunting a UAC prompt that never happened.
    """
    readback = read_schedule(task_name)
    if readback.found is False:
        logger.info("Scheduled task '%s' removal confirmed via read-back.", task_name)
        return True, "Schedule removed and confirmed."
    logger.warning("%s of '%s' could not be confirmed via read-back.", path_label, task_name)
    # WARNING + verb="remove": the task may still be gone — and a removal must never log
    # "Failed to register task", which is the line the partner doc points an IT reader at.
    return _fail(task_name, on_unconfirmed, verb="remove", level=logging.WARNING)


def _register_elevated(
    *,
    task_name: str,
    user: str,
    kind: PrincipalKind,
    run_time: str,
    exe_path: Path,
    arguments: str,
    working_dir: Path,
    run_as_password: str | None,
    run_highest: bool,
    wake_to_run: bool,
) -> tuple[bool, str]:
    """Register the unattended task behind ONE UAC prompt; confirm via read-back.

    The password rides ONLY the DPAPI-sealed request file — never argv (ShellExecuteEx
    gets only ``--elevated-apply`` + the two handshake paths), never any process env,
    never a log. The child is DistrictSync ITSELF (S1b — ``src/scheduler/elevated_apply``),
    running the SAME ``task_com.register_task_definition`` the direct path calls: the
    single-source property is structural now, not a shared script string. Success requires
    BOTH the child's ``ok`` AND a positive ``read_schedule`` confirmation; the handshake
    files are deleted in ``finally``.

    ``kind`` rides the payload so the privileged half re-validates the PRINCIPAL by its own
    kind rather than re-inferring one (plan 0049 S-3): the child's ladder would otherwise put
    every account through ``validate_run_as_user``, whose charset has no ``$`` — and since
    every unattended registration comes through here, that single line decides whether a
    managed service account is reachable at all. ``run_as_password`` is now ``str | None``
    because a managed service account legitimately carries none.
    """
    payload: dict[str, object] = {
        "op": "register",
        "task_name": task_name,
        "user": user,
        "kind": kind.value,
        "run_time": run_time,
        "exe": str(exe_path),
        "arguments": arguments,
        "working_dir": str(working_dir),
        "password": run_as_password,
        "run_highest": run_highest,
        # DSYNC-37: a JSON boolean, validated as one in the child (``elevated_apply``).
        "wake_to_run": wake_to_run,
    }
    logger.info("Registering scheduled task '%s' via one-time elevation (UAC).", task_name)
    # DSYNC-119: the seam seals + launches (or, already elevated, starts the direct child) and
    # cleans the DPAPI-sealed file the moment it exists in its own finally (security F2).
    try:
        run = run_elevated_op(payload)
        outcome = run.outcome

        fail = _map_pre_consent_failure(outcome)
        if fail is not None:
            logger.error("Elevated registration of '%s' did not start: %s", task_name, fail)
            return _fail(task_name, fail, verb="register")
        if outcome.result is ElevationResult.TIMEOUT:
            # Post-consent timeout: the terminated child may already have registered — confirm.
            logger.warning("Elevated registration of '%s' timed out; confirming via read-back.", task_name)
            return _confirm_registration(
                task_name,
                on_unconfirmed=_timeout_message(run, uac=_MSG_ELEVATION_TIMEOUT),
                path_label="Elevated registration",
                requested_user=user,
                requested_kind=kind,
            )

        result = run.result
        if result is None:
            logger.error("Elevated registration of '%s' produced no readable result.", task_name)
            return _confirm_registration(
                task_name,
                on_unconfirmed=_MSG_ELEVATION_NO_RESULT,
                path_label="Elevated registration",
                requested_user=user,
                requested_kind=kind,
            )
        if not result.get("ok"):
            child_msg = str(result.get("message", ""))
            if _DIFFERENT_ACCOUNT_SENTINEL in child_msg:
                # Log the FIXED canonical, never child_msg — the sentinel carries the DSYNC_
                # prefix no admin-facing string (or log line) may republish.
                return _fail(task_name, _MSG_DIFFERENT_ACCOUNT, verb="register")
            msg = _sanitize_child_message(child_msg)
            # ORDER IS LOAD-BEARING: recover the code from the message the CHILD sent, before
            # the re-label. `hresult_for` is the inverse of task_com's table and knows nothing
            # about `_MSG_ELEVATED_ACCESS_DENIED`, so re-labelling first would log
            # `[HRESULT n/a]` for the one arm whose code we already have.
            scode = task_com.hresult_for(msg)
            if msg == task_com.MSG_ACCESS_DENIED:
                msg = _MSG_ELEVATED_ACCESS_DENIED
            return _fail(task_name, msg, verb="register", scode=scode)
        # The child reported ok — CONFIRM against the real task (exit code alone is not success).
        return _confirm_registration(
            task_name,
            on_unconfirmed=_MSG_ELEVATION_NO_RESULT,
            path_label="Elevated registration",
            requested_user=user,
            requested_kind=kind,
        )
    except (OSError, RuntimeError, ValueError):
        # The PRE-CONSENT handshake (DPAPI seal, profile dir, icacls) could raise straight
        # past the (ok, message) contract to the view's floor, with zero log lines — the
        # exact "nothing informative in the log" shape SD60 reported. `elevation.write_request`
        # -> `paths.user_data_dir()` can raise `RuntimeError` (unusable dir) or `ValueError`
        # (a relative `DISTRICTSYNC_DATA_DIR`) in addition to `OSError` — all three are the
        # same pre-consent shape, so all three are caught here. The detail is not
        # admin-actionable, so the canonical generic is returned; the log line is the record.
        return _fail(task_name, task_com.MSG_OPERATION_FAILED, verb="register")


def delete_task_elevated(task_name: str) -> tuple[bool, str]:
    """Remove a scheduled task behind ONE UAC prompt, CONFIRMED against the real task.

    Used when the plain COM :func:`delete_task` fails with access-denied because
    the task was registered with ``RunLevel Highest``. The delete rides the SAME
    ``--elevated-apply`` child + DPAPI request as registration (uniform handshake; no
    secret in this payload, but sealing it costs nothing and keeps ONE request format).
    Removal is only reported as success when ``read_schedule`` confirms the task is gone
    (``found=False``) — the child's self-reported ``ok`` is never trusted on its own
    (security F4); an unconfirmed removal returns ``_MSG_ELEVATION_REMOVE_UNCONFIRMED``.
    A cross-account consent maps to ``_MSG_DIFFERENT_ACCOUNT`` here exactly as it does on
    the register path: the child's request-read rung serves BOTH ops (plan 0047, A8), and
    without the leg the sentinel would collapse into a detail-free floor.
    """
    task_name = validate_task_name(task_name)
    try:
        logger.info("Removing scheduled task '%s' via one-time elevation (UAC).", task_name)
        run = run_elevated_op({"op": "delete", "task_name": task_name})
        outcome = run.outcome

        fail = _map_pre_consent_failure(outcome)
        if fail is not None:
            return _fail(task_name, fail, verb="remove")
        if outcome.result is ElevationResult.TIMEOUT:
            return _confirm_removal(
                task_name,
                on_unconfirmed=_timeout_message(run, uac=_MSG_ELEVATION_REMOVE_UNCONFIRMED),
                path_label="Elevated removal",
            )

        result = run.result
        if result is None:
            # The child wrote nothing — a read-back can still tell us whether it was removed.
            return _confirm_removal(
                task_name, on_unconfirmed=_MSG_ELEVATION_REMOVE_UNCONFIRMED, path_label="Elevated removal"
            )
        if not result.get("ok"):
            child_msg = str(result.get("message", ""))
            if _DIFFERENT_ACCOUNT_SENTINEL in child_msg:
                # A8: the child's request-read rung serves BOTH ops, so a cross-account
                # consent reaches the REMOVE path too. Without this leg the sentinel is
                # collapsed by _sanitize_child_message into a no-detail floor and the admin
                # is told to "include the detail shown here" with no detail at all.
                return _fail(task_name, _MSG_DIFFERENT_ACCOUNT, verb="remove")
            msg = _sanitize_child_message(child_msg)
            return _fail(task_name, msg, verb="remove", scode=task_com.hresult_for(msg))
        # The child reported ok — CONFIRM the task is actually gone before claiming removal.
        return _confirm_removal(
            task_name, on_unconfirmed=_MSG_ELEVATION_REMOVE_UNCONFIRMED, path_label="Elevated removal"
        )
    except (OSError, RuntimeError, ValueError):
        # The SAME pre-consent guard `_register_elevated` carries, on the REMOVE path: the
        # handshake (DPAPI seal, profile dir, icacls) could raise straight past the
        # (ok, message) contract to the view's floor with zero log lines. Half a funnel is
        # not a funnel — a failed removal is exactly the "nothing informative in the log"
        # shape this slice exists to close. `elevation.write_request` ->
        # `paths.user_data_dir()` can raise `RuntimeError`/`ValueError` too (see the
        # register-path twin above) — the detail is not admin-actionable, so the canonical
        # generic is returned and the anchored line is the record.
        return _fail(task_name, task_com.MSG_OPERATION_FAILED, verb="remove")


@dataclass(frozen=True)
class ScheduleReadback:
    """The tri-state result of reading the real Windows scheduled task (D4).

    ``found`` is the load-bearing tri-state — the pure ``ui_flet.schedule_status``
    module maps it to LIVE / MISSING / UNKNOWN and NEVER asserts "scheduled" from a
    config hint when the query itself failed:

      - ``True``  — the task exists (``next_run`` / ``last_run`` / ``last_result`` /
        ``action_path`` populated as available).
      - ``False`` — the task was definitively queried and is absent
        (``task_com.HR_NOT_FOUND``) → the honest "not scheduled" signal.
      - ``None``  — the query itself failed (pywin32 missing, timeout, access
        denied, an elevated-registered task unreadable by a filtered token, or a
        non-Windows host) → "we couldn't confirm right now", NEVER "absent".

    Datetimes are NAIVE-LOCAL ISO strings from ``task_com`` (the COM layer strips
    pywin32's lying ``+00:00``); ``last_result`` is the task's ``LastTaskResult``
    HRESULT (0 = last run ok). All fields are total — a field the query couldn't
    supply is ``None``. ``error`` carries a canonical, secret-free one-liner on the
    ``found=None`` path (diagnostic only).

    ``run_as`` / ``logon_type`` (plan 0049 S-3) are the live task's own
    ``Definition.Principal``, and they are **for display and diagnosis only**. Today their
    single consumer is :func:`_warn_on_principal_mismatch`, which logs and fails open. They
    are a SECOND, independent source of a fact ``AppConfig.schedule_run_as_user`` already
    records; ``schedule_probe.foreign_task_account`` deliberately keeps reading the RECORD,
    because a live read that can come back ``None`` (an elevated-registered task under a
    filtered token) must not be able to turn a suppression on and off.
    """

    found: bool | None
    next_run: str | None = None
    last_run: str | None = None
    last_result: int | None = None
    action_path: str | None = None
    run_as: str | None = None
    logon_type: int | None = None
    #: The live task's ``Settings.WakeToRun`` (DSYNC-37) — display and "Copy details" only.
    wake_to_run: bool | None = None
    error: str | None = None


def read_schedule(task_name: str) -> ScheduleReadback:
    """Read the real Windows scheduled task, tri-state (D4). Never raises.

    **In-process COM since plan 0041 Slice 1a** — no ``powershell.exe`` child, no
    ``-EncodedCommand``, no console-flash risk: this probe fires on nearly every nav
    click, which made the retired subprocess the product's highest-frequency AV surface.
    The work runs on a bounded daemon worker (``task_com.bounded``, same 10s budget the
    subprocess had) with its own COM apartment.

    Classification (HRESULT-keyed — never Windows' locale-dependent message text):
      - the task reads back → ``found=True`` + facts (invariant-ISO datetimes, the
        never-run 1899-epoch nulled, ``LastTaskResult`` unsigned, and since plan 0049
        S-3 the task's own ``run_as`` / ``logon_type``, for display only).
      - ``0x80070002`` (the definitive not-found; unwrapped from ``excepinfo`` — the
        outer ``hresult`` is just ``DISP_E_EXCEPTION``) → ``found=False``.
      - access denied, RPC failure, COM init failure, a timed-out worker, pywin32
        missing from the build → ``found=None`` (UNKNOWN, never "absent").
      - non-Windows host → ``found=None`` with the platform note.

    Args:
        task_name: the task name; validated via :func:`validate_task_name` first.
    """
    if sys.platform != "win32":
        return ScheduleReadback(found=None, error=_MSG_NOT_WINDOWS)

    # Guard validation so an invalid name degrades to UNKNOWN rather than raising — the probe
    # contract ("never raises") holds for every caller (the name is a config value, not PII).
    try:
        task_name = validate_task_name(task_name)
    except ValueError:
        return ScheduleReadback(found=None, error="The scheduled task name is not valid.")

    try:
        facts = task_com.bounded(
            lambda: task_com.read_task(task_name),
            timeout_s=task_com.READ_TIMEOUT_S,
            label="read",
        )
    except task_com.BoundedTimeout:
        return ScheduleReadback(found=None, error="The schedule query timed out.")
    except ImportError:
        # pywin32 missing (a frozen build that failed to bundle it) → the query could
        # not run → UNKNOWN, never "absent" (contract row 10).
        return ScheduleReadback(found=None, error=task_com.MSG_COM_UNAVAILABLE)
    except task_com.TaskComError as exc:
        if exc.scode == task_com.HR_NOT_FOUND:
            return ScheduleReadback(found=False)
        return ScheduleReadback(found=None, error=exc.message)
    except Exception as exc:  # noqa: BLE001 - the never-raises probe contract: classify, don't propagate
        logger.warning("Schedule read-back failed unexpectedly: %s", type(exc).__name__)
        return ScheduleReadback(found=None, error="The schedule query failed.")

    return ScheduleReadback(
        found=True,
        next_run=facts.next_run,
        last_run=facts.last_run,
        last_result=facts.last_result,
        action_path=facts.action_path,
        run_as=facts.run_as,
        logon_type=facts.logon_type,
        wake_to_run=facts.wake_to_run,
    )
