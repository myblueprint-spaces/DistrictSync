"""Generic Windows per-operation elevation IPC primitive (Plan 0029, D5).

This module contains **no Task-Scheduler logic** — it is the reusable privilege-
elevation plumbing that ``src/scheduler/windows.py`` consumes to run one bounded
elevated PowerShell operation behind a single UAC prompt, without the app itself
ever running as administrator.

**Security model — where the secret lives at each hop (audited end-to-end):**

  - **Inbound (parent → elevated child), password-bearing.** The caller's payload
    (which may contain a Windows account password) is JSON-encoded and sealed with
    **DPAPI at CurrentUser scope** (:func:`protect_blob`) plus a fixed app-scoped
    optional-entropy constant, then written to a random-named ``dsync_elev_*.req``
    file under :func:`~src.utils.paths.handshake_dir` — the PER-USER location in every
    scope, never a shared machine-scoped profile — with an explicit owner-only
    DACL. **CurrentUser scope is the confidentiality boundary:** only the same
    user SID can decrypt the blob — an over-the-shoulder UAC consent under a
    *different* administrator account literally cannot decrypt it, so the child
    **fails closed**. LocalMachine scope is NEVER used (it would let any account on
    the box decrypt, downgrading a domain credential's confidentiality). The
    password therefore rides ONLY the DPAPI-sealed file — never argv (ShellExecuteEx
    gets only the encoded bootstrap + paths), never the parent's environment,
    never a log.

  - **Outbound (child → parent), no secret.** The child writes a **plaintext** JSON
    result (``{ok, message}``) **atomically** (temp + rename). It carries a
    sanitized ok/message only — never the password — so it does not need DPAPI
    (encrypting it would add nothing; panel-rejected). :func:`read_result` reads it
    defensively (missing / partial / unparseable → ``None``, never raises).

  - **Launch + wait.** :func:`run_elevated` uses ``ShellExecuteExW`` with
    ``lpVerb="runas"`` on the CALLER'S binary — since plan 0041 S1b that is
    **DistrictSync itself in ``--elevated-apply`` mode** (the caller passes an
    absolute ``sys.executable``; the elevated-target trade is contract row 15,
    owner-acknowledged). ``icacls`` below stays pinned to its absolute System32
    path via :func:`src.utils.helpers.system_binary`. ``SEE_MASK_NOCLOSEPROCESS``
    + ``SW_HIDE``, then a **bounded** ``WaitForSingleObject`` (never ``INFINITE``;
    on timeout the child is terminated) and ``GetExitCodeProcess``; the handle is
    always closed. Outcomes: ``LAUNCH_FAILED`` / ``DECLINED`` (``ERROR_CANCELLED``
    1223) / ``TIMEOUT`` / ``COMPLETED(exit_code)``. UAC-success is only ever
    *confirmed* by the caller reading the real task back — never from an exit code.

  - **Hygiene.** :func:`sweep_orphans` best-effort deletes stale handshake files at
    both app entry points, so a crash between write and cleanup can't leave a
    lingering (DPAPI-sealed, SID-locked) request file around. (DSYNC-119: an
    elevated session skips the sweep; the next unelevated start does it.)

  - **Already elevated: the DIRECT child (DSYNC-119).** :func:`run_detached` starts
    the same ``--elevated-apply`` child by ``CreateProcess`` — no ShellExecute, no
    prompt, no DPAPI (the child gets the parent's elevated token, and over a WinRM /
    SSH network logon the seal cannot even be made). The payload rides an inherited
    anonymous pipe on the child's STDIN, the sanitized result comes back on its
    STDOUT (:func:`parse_result`), the child is detached from the console, the Ctrl+C
    group and the job, and a timeout never terminates it. The password is still in
    no argv, no environment, no file and no log.

All Windows-only ``ctypes`` calls execute only under a ``sys.platform == "win32"``
guard (and are individually mockable seams), so the module imports and its
orchestration is unit-tested on any platform; the real DPAPI round-trip is a
Windows-only, UAC-free test.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import secrets
import subprocess  # nosec B404 - icacls (owner-only DACL) is a trusted System32 binary
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from src.utils import paths
from src.utils.dpapi import CRYPTPROTECT_UI_FORBIDDEN, dpapi_call
from src.utils.helpers import subprocess_no_window_flags, system_binary

logger = logging.getLogger(__name__)

# Fixed app-scoped optional entropy for DPAPI. NOT a secret — it is a namespacing /
# tamper-binding value that BOTH sides (Python here + the PowerShell child) must
# supply identically. Exposed as the UTF-8 string so the child can rebuild the exact
# same bytes via ``[Text.Encoding]::UTF8.GetBytes(...)`` (single source of the value).
DPAPI_ENTROPY_UTF8 = "DistrictSync/elevation/v1"
_DPAPI_ENTROPY = DPAPI_ENTROPY_UTF8.encode("utf-8")

# Random-named handshake files live under handshake_dir() with this prefix so the
# startup sweep can find orphans and so they are excluded from any *.csv delivery glob.
_HANDSHAKE_PREFIX = "dsync_elev_"

# The child result is a tiny sanitized {ok, message} JSON. Cap the read so a corrupt /
# runaway file can never be slurped whole — anything larger is treated as unparseable (None).
_MAX_RESULT_BYTES = 64 * 1024

# ShellExecuteEx / process-wait constants.
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SW_HIDE = 0
_ERROR_CANCELLED = 1223  # user declined the UAC prompt
_WAIT_TIMEOUT = 0x00000102


class ElevationResult(Enum):
    """The bounded outcome of a single elevated launch (never a raw win32 code)."""

    COMPLETED = "completed"  # the child ran to exit — inspect exit_code / read the result file
    DECLINED = "declined"  # ShellExecuteEx returned ERROR_CANCELLED (1223) — user said No
    TIMEOUT = "timeout"  # the child did not exit within the bounded wait — terminated
    LAUNCH_FAILED = "launch_failed"  # ShellExecuteEx failed for another reason / non-Windows
    # DSYNC-119: the request could not be DPAPI-sealed, so nothing was launched. Measured over WinRM (and the same
    # network-logon class over SSH): the logon carries no credentials to unlock the user's DPAPI master key. Only
    # ever reported by the NON-elevated path; an elevated session never seals (``windows.run_elevated_op``).
    SEAL_UNAVAILABLE = "seal_unavailable"


#: DSYNC-119: the ONE spelling of what to do when this session cannot hand a change to the permission prompt.
#: Every caller's refusal copy embeds it (the CLI lines, the window's classifier, the grant window).
ELEVATED_SHELL_ADVICE = (
    "Run DistrictSync.exe from an elevated (administrator) PowerShell or command prompt; "
    "over remote PowerShell or SSH, connect as an administrator."
)


#: DSYNC-119 review: the DPAPI ``CryptProtectData`` errors that mean "this LOGON has no credentials to seal with" (a
#: WinRM or SSH network logon), as unsigned 32-bit codes. ``SEC_E_DELEGATION_REQUIRED`` (0x80090345, "the computer
#: must be trusted for delegation") is the code measured over WinRM; ``NTE_BAD_KEY_STATE`` (0x8009000B, "key not valid
#: for use in specified state") is the same class reached when the master key cannot be unlocked. ONLY these get the
#: "use an elevated shell" refusal; any other DPAPI error is a plain ``OSError`` (the caller's "could not start").
SEAL_NETWORK_LOGON_CODES = frozenset({0x80090345, 0x8009000B})


class SealUnavailable(OSError):
    """The DPAPI CurrentUser seal failed with the network-logon class (DSYNC-119). Carries the code, no payload text.

    An ``OSError`` on purpose: every existing ``except OSError`` around a handshake still catches it, so a caller
    that has not learnt the new outcome degrades to its old "could not start" rather than a traceback.
    """

    def __init__(self, code: int) -> None:
        self.code = code
        super().__init__(f"The elevation request could not be protected for this Windows logon (0x{code:08X}).")


#: The child is started by CreateProcess with these flags when the session is ALREADY elevated (DSYNC-119 review).
#: ``DETACHED_PROCESS``: no console, so closing the parent's console window or a console control event cannot reach
#: it (and no window: ``CREATE_NO_WINDOW`` is ignored beside it, so it is never passed). ``CREATE_NEW_PROCESS_GROUP``:
#: Ctrl+C / Ctrl+Break in the parent's group are not delivered to it. ``CREATE_BREAKAWAY_FROM_JOB``: a job the parent
#: runs in (WinRM's shell host, sshd's session) does not take the child down when the session ends.
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_CHILD_FLAGS = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
_ERROR_ACCESS_DENIED = 5  # CreateProcess's answer when the parent's job does not allow breakaway


@dataclass(frozen=True)
class ElevationOutcome:
    """The result of :func:`run_elevated` — a bounded state, never a raw error."""

    result: ElevationResult
    exit_code: int | None = None
    error: str | None = None


# --------------------------------------------------------------------------- #
# DPAPI (CurrentUser scope) — the inbound password-bearing channel.            #
# --------------------------------------------------------------------------- #


def _dpapi(func_name: str, data: bytes, entropy: bytes) -> bytes:
    """Call ``CryptProtectData`` / ``CryptUnprotectData`` at CurrentUser scope.

    Name, signature and behaviour are unchanged; the ctypes body moved to
    :func:`src.utils.dpapi.dpapi_call` (plan 0049 S-1a-i.1) so the machine secret store
    can reuse it without ``src/sftp`` importing from ``src/scheduler``.

    ``flags=CRYPTPROTECT_UI_FORBIDDEN`` — **not** ``0``, and never
    ``CRYPTPROTECT_LOCAL_MACHINE``. The first is load-bearing: without it DPAPI may raise
    a modal prompt inside the ``SW_HIDE`` elevated child or the non-interactive nightly,
    turning a clean ``OSError`` into a bounded-wait hang. The second is the 2026-06-25
    decision — this blob crosses a privilege boundary within ONE user, and the CurrentUser
    SID binding IS its confidentiality boundary.

    Raises ``OSError`` on any API failure (a wrong-entropy or cross-SID unprotect returns
    FALSE → we raise, so the caller fails closed).
    """
    return dpapi_call(func_name, data, entropy, flags=CRYPTPROTECT_UI_FORBIDDEN)


def protect_blob(data: bytes) -> bytes:  # pragma: no cover - thin Windows-only wrapper
    """DPAPI-seal ``data`` at CurrentUser scope with the app entropy. Never logs contents."""
    return _dpapi("CryptProtectData", data, _DPAPI_ENTROPY)


def unprotect_blob(data: bytes) -> bytes:  # pragma: no cover - thin Windows-only wrapper
    """DPAPI-unseal ``data`` (CurrentUser scope, app entropy). Raises on cross-SID / tamper."""
    return _dpapi("CryptUnprotectData", data, _DPAPI_ENTROPY)


# --------------------------------------------------------------------------- #
# Request / result handshake files.                                           #
# --------------------------------------------------------------------------- #


def _current_user() -> str:
    """The current account (``DOMAIN\\user`` when available) for the owner-only DACL grant."""
    domain = os.environ.get("USERDOMAIN", "")
    username = os.environ.get("USERNAME", "")
    if domain and username:
        return f"{domain}\\{username}"
    if username:
        return username
    import getpass

    return getpass.getuser()


def _set_owner_only_dacl(path: Path) -> None:  # pragma: no cover - Windows-only icacls call
    """Restrict ``path`` to the current user only (defense-in-depth).

    Chosen mechanism = ``icacls`` (a trusted System32 binary, auditable, no new
    dependency, shell=False) over a large ``SetNamedSecurityInfo`` ctypes dance,
    **because the DPAPI CurrentUser encryption is the real confidentiality boundary**
    — another account cannot decrypt the blob even with raw byte access. The DACL
    only additionally restricts read access on a shared box, so it is best-effort:
    an ``icacls`` failure is logged, never fatal (DPAPI still guarantees secrecy).
    """
    if sys.platform != "win32":
        return
    owner = _current_user()
    try:
        # icacls.exe by ABSOLUTE System32 path (system_binary) — a bare name would let
        # CreateProcess's search order (calling-exe dir + CWD before System32) substitute
        # a planted binary and hand it the path of the DPAPI-sealed credential file.
        result = subprocess.run(  # nosec B603 - absolute System32 binary, our own file, shell=False
            [system_binary("icacls.exe"), str(path), "/inheritance:r", "/grant:r", f"{owner}:F"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=subprocess_no_window_flags(),  # no console flash in the windowed exe
        )
        if result.returncode != 0:
            logger.warning(
                "Could not set owner-only ACL on the elevation request file "
                "(icacls exit %s); DPAPI CurrentUser encryption remains the boundary.",
                result.returncode,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning(
            "Could not set owner-only ACL on the elevation request file (%s); "
            "DPAPI CurrentUser encryption remains the boundary.",
            exc,
        )


def write_request(payload: dict[str, object]) -> Path:
    """Seal ``payload`` (may contain a password) into a random DPAPI-encrypted request file.

    Returns the request file path. The bytes on disk are DPAPI-opaque (CurrentUser
    scope + app entropy) — NOT plaintext-readable — and the file is given an
    owner-only DACL. The caller deletes it after the elevated operation.

    The file lives under :func:`~src.utils.paths.handshake_dir` — the PER-USER location
    in every scope (plan 0049 D0). On a machine-scoped install the profile is shared and
    ``runs/`` grants the service principal Modify; a CurrentUser-sealed, SID-locked blob
    must not follow the profile into a directory another principal can write. The
    directory is created HERE (``handshake_dir`` itself never creates).
    """
    raw = json.dumps(payload).encode("utf-8")
    try:
        protected = protect_blob(raw)
    except OSError as exc:
        # DSYNC-119: the Windows error number is logged (never the payload, which may carry a password), and ONLY
        # the measured network-logon class is typed as SealUnavailable, so the seam says "use an elevated shell"
        # for that and nothing else. Any other DPAPI failure propagates as the plain OSError it was.
        code = getattr(exc, "code", None)
        unsigned = None if code is None else int(code) & 0xFFFFFFFF
        shown = "unknown" if unsigned is None else f"0x{unsigned:08X}"
        logger.error("The elevation request could not be protected for the permission prompt (DPAPI error %s).", shown)
        if unsigned in SEAL_NETWORK_LOGON_CODES:
            raise SealUnavailable(unsigned) from exc
        raise
    directory = paths.handshake_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_HANDSHAKE_PREFIX}{secrets.token_hex(16)}.req"
    path.write_bytes(protected)
    _set_owner_only_dacl(path)
    return path


def new_result_path() -> Path:
    """Reserve (do NOT create) a random result-file path the elevated child will write.

    Same per-user :func:`~src.utils.paths.handshake_dir` as :func:`write_request`; the
    DIRECTORY is created here so the elevated child always has somewhere to write, while
    the result FILE itself is left for the child.
    """
    directory = paths.handshake_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{_HANDSHAKE_PREFIX}{secrets.token_hex(16)}.res"


def read_result(path: Path) -> dict[str, object] | None:
    """Read the child's plaintext JSON result. Missing / partial / unparseable → ``None``; never raises.

    The child writes the result atomically (temp + rename), so a partially-written
    file is never observed under ``path``; a defensive parse still degrades any
    surprise to ``None`` rather than raising.
    """
    try:
        if not path.exists():
            return None
        if path.stat().st_size > _MAX_RESULT_BYTES:
            return None  # oversized → treat as unparseable rather than slurp it whole
        text = path.read_text(encoding="utf-8-sig")
        data = json.loads(text)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def parse_result(output: bytes | None) -> dict[str, object] | None:
    """The direct child's result: the LAST non-blank line of its stdout, as a JSON object. Never raises (DSYNC-119).

    The same sanitized ``{ok, message, ...}`` the UAC child writes to its result file, held to the same size cap.
    The last line rather than the whole stream, so a stray line written before the result cannot hide it; anything
    unreadable is ``None``, exactly what :func:`read_result` answers for a missing or garbled file.
    """
    if not output:
        return None
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines or len(lines[-1]) > _MAX_RESULT_BYTES:
        return None
    try:
        data = json.loads(lines[-1].decode("utf-8-sig"))
    except ValueError:  # UnicodeDecodeError and JSONDecodeError are both ValueErrors
        return None
    return data if isinstance(data, dict) else None


def sweep_orphans(max_age_s: float = 3600.0) -> int:
    """Best-effort delete stale ``dsync_elev_*`` handshake files (older than ``max_age_s``).

    Called at both app entry points so a crash between write and cleanup cannot
    leave a lingering (SID-locked, DPAPI-sealed) request file around. Fresh files
    (an in-flight handshake) are left untouched. Never raises — returns the count deleted.

    Sweeps :func:`~src.utils.paths.handshake_dir` (per-user in every scope) and returns
    **0 when that directory does not exist**: this runs UNCONDITIONALLY at both entry
    points, so materialising the directory here would have every nightly under a service
    principal create an empty second profile — the split-brain plan 0049 D0 forbids.
    """
    try:
        directory = paths.handshake_dir()
        if not directory.is_dir():
            return 0
        candidates = list(directory.glob(f"{_HANDSHAKE_PREFIX}*"))
    except OSError:
        return 0
    now = time.time()
    removed = 0
    for candidate in candidates:
        try:
            if now - candidate.stat().st_mtime > max_age_s:
                candidate.unlink()
                removed += 1
        except OSError:
            continue
    return removed


# --------------------------------------------------------------------------- #
# Elevated launch — ShellExecuteExW("runas") on the absolute System32 path.    #
# --------------------------------------------------------------------------- #


class _ShellExecuteInfoW(ctypes.Structure):
    """Win32 ``SHELLEXECUTEINFOW`` (the hIcon/hMonitor union collapsed to one handle field)."""

    _fields_ = (
        ("cbSize", ctypes.c_uint32),
        ("fMask", ctypes.c_uint32),
        ("hwnd", ctypes.c_void_p),
        ("lpVerb", ctypes.c_wchar_p),
        ("lpFile", ctypes.c_wchar_p),
        ("lpParameters", ctypes.c_wchar_p),
        ("lpDirectory", ctypes.c_wchar_p),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", ctypes.c_wchar_p),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", ctypes.c_uint32),
        ("hIconOrMonitor", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    )


def _kernel32() -> ctypes.CDLL:  # pragma: no cover - Windows-only DLL handle
    return ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]


def _shell_execute_runas(file: str, params: str) -> tuple[int, int]:  # pragma: no cover - Windows-only ctypes
    """Show the UAC prompt and start ``file params`` elevated, hidden.

    Returns ``(hProcess, 0)`` on success (the child process handle, kept open via
    ``SEE_MASK_NOCLOSEPROCESS``) or ``(0, GetLastError())`` on failure — a
    ``GetLastError()`` of 1223 means the user declined the prompt.
    """
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)  # type: ignore[attr-defined]
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfoW)]
    shell32.ShellExecuteExW.restype = ctypes.c_bool

    sei = _ShellExecuteInfoW()
    sei.cbSize = ctypes.sizeof(_ShellExecuteInfoW)
    sei.fMask = _SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = file
    sei.lpParameters = params
    sei.nShow = _SW_HIDE
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        return 0, ctypes.get_last_error()  # type: ignore[attr-defined]
    return int(sei.hProcess or 0), 0


def _wait_for_process(handle: int, timeout_ms: int) -> int:  # pragma: no cover - Windows-only ctypes
    """Bounded ``WaitForSingleObject`` — returns ``WAIT_TIMEOUT`` (0x102) on timeout."""
    kernel32 = _kernel32()
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    return int(kernel32.WaitForSingleObject(ctypes.c_void_p(handle), ctypes.c_uint32(timeout_ms)))


def _get_exit_code(handle: int) -> int:  # pragma: no cover - Windows-only ctypes
    kernel32 = _kernel32()
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.GetExitCodeProcess.restype = ctypes.c_bool
    code = ctypes.c_uint32(0)
    kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
    return int(code.value)


def _terminate_process(handle: int) -> None:  # pragma: no cover - Windows-only ctypes
    kernel32 = _kernel32()
    kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.TerminateProcess(ctypes.c_void_p(handle), ctypes.c_uint32(1))


def _close_handle(handle: int) -> None:  # pragma: no cover - Windows-only ctypes
    kernel32 = _kernel32()
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle(ctypes.c_void_p(handle))


def run_elevated(file: str, params: str, *, timeout_s: float) -> ElevationOutcome:
    """Run one process elevated behind a single UAC prompt — bounded, never raises.

    Generalised from the retired ``run_elevated_powershell`` at plan 0041 S1b: the
    elevated child is now the CALLER'S binary (DistrictSync itself in
    ``--elevated-apply`` mode) rather than System32 PowerShell. ``params`` must carry
    NO secret (the secret rides the DPAPI request file the child reads) — the argv of an
    elevated process is visible to the user's other processes.

    The elevated-target trade this generalisation makes (an exe in a user-writable
    location until the installer/signing land) is plan 0041 contract row 15 — an
    owner-acknowledged decision (DECISIONS 2026-08-05), not a drift: UAC is not a
    Microsoft security boundary, and the consent dialog's publisher line is the
    user-visible integrity signal once the exe is signed.

    The launch is hidden, with a bounded wait (never ``INFINITE``). Maps every path to a
    bounded :class:`ElevationOutcome`.
    """
    if sys.platform != "win32":
        return ElevationOutcome(ElevationResult.LAUNCH_FAILED, error="Elevation is only available on Windows.")

    handle, err = _shell_execute_runas(file, params)
    if not handle:
        if err == _ERROR_CANCELLED:
            return ElevationOutcome(ElevationResult.DECLINED)
        return ElevationOutcome(ElevationResult.LAUNCH_FAILED, error=f"ShellExecuteEx failed (error {err}).")

    try:
        wait = _wait_for_process(handle, int(timeout_s * 1000))
        if wait == _WAIT_TIMEOUT:
            _terminate_process(handle)
            return ElevationOutcome(ElevationResult.TIMEOUT)
        return ElevationOutcome(ElevationResult.COMPLETED, exit_code=_get_exit_code(handle))
    finally:
        _close_handle(handle)


# --------------------------------------------------------------------------- #
# DSYNC-119: the DIRECT child, for a session that is ALREADY elevated.         #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class DetachedRun:
    """What :func:`run_detached` came back with: the bounded outcome, and the child's stdout once it exited."""

    outcome: ElevationOutcome
    output: bytes | None = None
    broke_away: bool = False


def _spawn_detached(argv: list[str], flags: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # nosec B603 - our own exe, a list argv, shell=False; the payload rides stdin
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        shell=False,
        close_fds=True,
    )


def run_detached(argv: list[str], stdin_bytes: bytes, *, timeout_s: float) -> DetachedRun:
    """Start ``argv`` as a DETACHED child, hand it ``stdin_bytes``, and wait a bounded time. Never raises (DSYNC-119).

    For a session that is ALREADY elevated: the child inherits the parent's (elevated) token, so there is no UAC
    prompt and nothing to seal. The review found that running the op IN this process let a dropped WinRM / SSH
    session, Ctrl+C or a closed window stop it halfway; a separate child that none of those reach finishes what it
    started:

    * **Spawn.** ``CreateProcess`` (never ShellExecute), a list argv, no shell, flags :data:`DETACHED_CHILD_FLAGS`
      plus :data:`CREATE_BREAKAWAY_FROM_JOB`. When the parent's job forbids breakaway, ``CreateProcess`` refuses with
      ``ERROR_ACCESS_DENIED`` and nothing started, so it is retried ONCE inside the job (still off the console and the
      Ctrl+C group), with a WARNING: in that host, ending the session can still end the change. Any other launch
      failure is ``LAUNCH_FAILED``.
    * **Payload.** ``stdin_bytes`` (it may carry a password) is written to an anonymous pipe only this parent and
      this child hold, then closed: never argv, never the environment, never a file, never a log.
    * **Result.** The child's stdout, a second anonymous pipe (``stderr`` is discarded); :func:`parse_result` reads it.
    * **Timeout.** A bounded wait (never infinite), and on expiry the child is NOT terminated: the ops it runs are
      bounded steps that must not stop between a delete and its re-register, so it is left to finish and the caller
      reports what a read-back can confirm (``TIMEOUT``, which every caller already resolves that way).
    """
    if sys.platform != "win32":
        return DetachedRun(ElevationOutcome(ElevationResult.LAUNCH_FAILED, error="Only available on Windows."))
    broke_away = True
    try:
        try:
            proc = _spawn_detached(argv, DETACHED_CHILD_FLAGS | CREATE_BREAKAWAY_FROM_JOB)
        except OSError as exc:
            if getattr(exc, "winerror", None) != _ERROR_ACCESS_DENIED:
                raise
            logger.warning(
                "This session's job does not allow the change to run outside it (no job breakaway), so it runs "
                "inside it: keep this session open until DistrictSync finishes."
            )
            broke_away = False
            proc = _spawn_detached(argv, DETACHED_CHILD_FLAGS)
    except (OSError, ValueError) as exc:
        detail = getattr(exc, "winerror", None) or type(exc).__name__
        return DetachedRun(ElevationOutcome(ElevationResult.LAUNCH_FAILED, error=f"CreateProcess failed ({detail})."))
    try:
        output, _ = proc.communicate(input=stdin_bytes, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        logger.warning(
            "The change is still running after %s seconds; it was left to finish, and is confirmed by reading back.",
            int(timeout_s),
        )
        return DetachedRun(ElevationOutcome(ElevationResult.TIMEOUT), broke_away=broke_away)
    return DetachedRun(
        ElevationOutcome(ElevationResult.COMPLETED, exit_code=proc.returncode), output=output, broke_away=broke_away
    )
