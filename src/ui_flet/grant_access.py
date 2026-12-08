"""The auto-grant window's COPY and its decision table — pure, no flet, no I/O (0049 S-1b-ii.2).

A second administrator on a machine-scoped install cannot open the shared profile until
Windows grants their account an ace on it (D5). This module owns two things:

* **which refusals offer a grant at all** (:func:`offers_grant`) — keyed on the TYPED
  :class:`~src.utils.paths.MachineScopeRefusedReason`, never on ``str(exc)``. Only an
  access denial is a grantable state; every other reason describes a folder a grant cannot
  repair, and the elevated op would refuse it anyway (``ProvisionStep.PRE_EXISTING``);
* **every string the window shows**, as constants, so the copy can be reviewed and swept as
  text rather than excavated from a render function.

**D5's non-administrator promise cannot be kept, and this copy says so — twice.** The
elevation handshake is DPAPI **CurrentUser** and ``elevated_apply`` maps a cross-SID
unprotect to ``DSYNC_DIFFERENT_ACCOUNT``, so an administrator approving the prompt *on
someone else's behalf* fails closed. That is stated up front (:data:`ASK_ADMIN_NOTE` —
before anyone walks down the hall) and again on the branch that catches it
(:attr:`~src.scheduler.provision_session.GrantOutcome.DIFFERENT_ACCOUNT`), rather than
promising something the handshake refuses.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from src.scheduler.elevation import ELEVATED_SHELL_ADVICE, OP_BUSY_ADVICE, STILL_RUNNING_ADVICE
from src.scheduler.provision_session import GrantOutcome
from src.utils.paths import MachineScopeRefusedReason

# --------------------------------------------------------------------------- #
# Copy — constants first, controls later.                                      #
# --------------------------------------------------------------------------- #

WINDOW_TITLE = "DistrictSync"

ASK_HEADLINE = "DistrictSync's settings on this computer are shared"
ASK_DETAIL = (
    "Someone set DistrictSync up for everyone who uses this computer, and Windows has not "
    "been told about your account yet. It only needs to be told once."
)
# Stated BEFORE the prompt, not after a wasted trip: Windows grants the account that ASKED,
# so an administrator approving for you does not work. See the module docstring.
ASK_ADMIN_NOTE = (
    "You need to be an administrator on this computer. Someone else approving the Windows "
    "prompt for you will not work — Windows only grants the account that asked."
)
ASK_PRIMARY_LABEL = "Ask Windows for permission"
ASK_REASSURANCE = "Nothing about your district, your folders or your nightly sync changes."

CLOSE_LABEL = "Close DistrictSync"

# DSYNC-118 (lab T20): the account is PROVABLY not in this computer's Administrators group, so the prompt can never
# grant it (Windows grants the account that asked, and only an administrator may approve for itself). No button, then:
# the cause, and who can help. Not "ask an administrator to open DistrictSync once": that gives THEIR account access,
# never this one (see :data:`DIFFERENT_ACCOUNT_DETAIL`).
NOT_ADMIN_HEADLINE = "Your Windows account is not an administrator on this computer"
NOT_ADMIN_DETAIL = (
    "Ask an administrator on this computer to give your account access, or open DistrictSync signed in to Windows as "
    "an administrator. Windows only grants access to an administrator who asks for their own account, so asking from "
    "here would not work. If you were just made an administrator, sign out of Windows and back in first."
)

# Failure copy — one entry per outcome, cause-first, and never a republished sentinel.
DECLINED_HEADLINE = "The Windows prompt was not approved"
DECLINED_DETAIL = "Nothing on this computer was changed. You can try again whenever you are ready."

DIFFERENT_ACCOUNT_HEADLINE = "A different administrator approved that prompt"
DIFFERENT_ACCOUNT_DETAIL = (
    "Windows only grants the account that asked, so approving on someone else's behalf does "
    "not work here. Either use this computer signed in to Windows as an administrator, or ask "
    "an administrator to open DistrictSync once themselves — that gives their own account "
    "access, and yours still needs this step."
)

REFUSED_HEADLINE = "Windows would not change the shared folder"
REFUSED_DETAIL = (
    "Nothing was changed. The shared folder may have been altered since DistrictSync was set "
    "up on this computer. Send the log to support."
)

UNCONFIRMED_HEADLINE = "That did not finish"
UNCONFIRMED_DETAIL = (
    "Windows did not report back in time, so we cannot say whether your account was granted. "
    "Close DistrictSync and open it again — if you land back here, try once more."
)

LAUNCH_FAILED_HEADLINE = "Windows would not show the permission prompt"
LAUNCH_FAILED_DETAIL = (
    "This usually means permission prompts are switched off on this computer. An "
    "administrator will need to open DistrictSync once themselves."
)

#: DSYNC-119: not elevated, and this session cannot seal the request for the prompt (remote PowerShell / SSH).
NEEDS_ELEVATED_SHELL_HEADLINE = "This session cannot show the permission prompt"
NEEDS_ELEVATED_SHELL_DETAIL = f"Nothing was changed. {ELEVATED_SHELL_ADVICE}"

#: DSYNC-119 review 2 (M1): another elevated change holds the lock, or the direct change outran the wait.
BUSY_HEADLINE = "Another DistrictSync change is still running"
BUSY_DETAIL = f"Nothing was changed. {OP_BUSY_ADVICE}"
STILL_RUNNING_HEADLINE = "The change is still running"
STILL_RUNNING_DETAIL = STILL_RUNNING_ADVICE

UNAVAILABLE_HEADLINE = "DistrictSync could not ask for permission"
UNAVAILABLE_DETAIL = "Nothing was changed. The details are in the log — send it to support."

RETRY_LABEL = "Try again"


@dataclass(frozen=True)
class GrantCopy:
    """One state of the window: a headline, a detail, and the ONE filled primary's label (``None``: no primary, the
    state a known non-administrator sees)."""

    headline: str
    detail: str
    primary_label: str | None


# The failure states, by outcome. A table rather than an if-chain so the completeness test
# ("every member that is not a success has copy") is one line and cannot rot.
_FAILURE_COPY: dict[GrantOutcome, GrantCopy] = {
    GrantOutcome.DECLINED: GrantCopy(DECLINED_HEADLINE, DECLINED_DETAIL, RETRY_LABEL),
    GrantOutcome.DIFFERENT_ACCOUNT: GrantCopy(DIFFERENT_ACCOUNT_HEADLINE, DIFFERENT_ACCOUNT_DETAIL, RETRY_LABEL),
    GrantOutcome.REFUSED: GrantCopy(REFUSED_HEADLINE, REFUSED_DETAIL, RETRY_LABEL),
    GrantOutcome.UNCONFIRMED: GrantCopy(UNCONFIRMED_HEADLINE, UNCONFIRMED_DETAIL, RETRY_LABEL),
    GrantOutcome.LAUNCH_FAILED: GrantCopy(LAUNCH_FAILED_HEADLINE, LAUNCH_FAILED_DETAIL, RETRY_LABEL),
    GrantOutcome.UNAVAILABLE: GrantCopy(UNAVAILABLE_HEADLINE, UNAVAILABLE_DETAIL, RETRY_LABEL),
    GrantOutcome.NEEDS_ELEVATED_SHELL: GrantCopy(
        NEEDS_ELEVATED_SHELL_HEADLINE, NEEDS_ELEVATED_SHELL_DETAIL, RETRY_LABEL
    ),
    GrantOutcome.BUSY: GrantCopy(BUSY_HEADLINE, BUSY_DETAIL, RETRY_LABEL),
    GrantOutcome.STILL_RUNNING: GrantCopy(STILL_RUNNING_HEADLINE, STILL_RUNNING_DETAIL, RETRY_LABEL),
}

# The refusals an added ace can fix. Everything else describes a folder whose owner,
# link-ness, inheritance or open-group ace is wrong — a grant would not repair any of them,
# and ``provisioning.apply_grant_current_user`` refuses outright on a directory its own
# trust predicate rejects. Keeping this a frozenset (not ``reason is INACCESSIBLE``) is what
# lets the completeness test enumerate the whole enum and pin BOTH sides of the answer.
# DSYNC-117: ``RUNS_UNWRITABLE`` is the second access denial — the root opens but ``runs/`` does not
# (a grant from an earlier build reached the root only). The same grant, now covering every
# protected folder, repairs it.
_GRANTABLE_REASONS = frozenset({MachineScopeRefusedReason.INACCESSIBLE, MachineScopeRefusedReason.RUNS_UNWRITABLE})


def offers_grant(reason: MachineScopeRefusedReason) -> bool:
    """Whether this refusal is one a one-time grant can fix.

    Total over the enum: an unrecognised member answers ``False``, so a reason added later
    without a decision here degrades to the existing repair dialog rather than sending an
    admin through a UAC prompt that cannot help.
    """
    return reason in _GRANTABLE_REASONS


def ask_copy(administrator: bool | None = None) -> GrantCopy:
    """The window's opening state: the ask itself, or, for an account PROVABLY not an administrator (``False``), the
    plain words with no primary. ``None`` (cannot tell) is the ask: the answer fails open (DSYNC-118)."""
    if administrator is False:
        return GrantCopy(NOT_ADMIN_HEADLINE, NOT_ADMIN_DETAIL, None)
    return GrantCopy(ASK_HEADLINE, ASK_DETAIL, ASK_PRIMARY_LABEL)


def failure_copy(outcome: GrantOutcome) -> GrantCopy | None:
    """The copy for a grant attempt that did not succeed; ``None`` for a success.

    ``None`` is not a floor — it is the honest answer for
    :attr:`~src.scheduler.provision_session.GrantOutcome.GRANTED`, which has no copy at all
    because the window does not paint it: it re-execs.
    """
    return _FAILURE_COPY.get(outcome)


# --------------------------------------------------------------------------- #
# Re-exec (the pure half)                                                      #
# --------------------------------------------------------------------------- #

# The dev-mode entry point. A frozen exe re-launches itself; a source checkout is run as
# ``python -m src.main``, and ``sys.argv[0]`` there is a file path whose relative imports do
# not survive being re-run as a script.
_DEV_MODULE = "src.main"


def reexec_argv() -> list[str]:
    """The argv a successful grant re-launches this process with.

    **The process is re-executed rather than retried in place.** A second ``ft.run`` in one
    process is not proven on the pinned Flet, and the profile pin, the log sink and every
    module that captured a path at import time would all have to be unwound by hand — a
    boot path is the last place to guess. A fresh process re-runs the real ladder from the
    top, which is also the only honest confirmation that the grant worked.

    Pure and returned rather than executed: :mod:`src.ui_flet.relaunch` hands it to
    ``subprocess.Popen`` as a LIST, so Windows quotes it (DSYNC-114 — ``os.execv`` did not,
    and an exe under ``Program Files`` split at the space).
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    return [sys.executable, "-m", _DEV_MODULE, *sys.argv[1:]]
