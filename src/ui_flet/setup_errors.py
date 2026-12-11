"""Pure schedule-error classifier for the Setup surface — the single source.

NO ``flet`` import, no UI-framework import — this is presentation-neutral, cheaply-tested
logic that maps a schedule-registration (or removal) failure into a calm, actionable,
plain-language message. The Flet Setup surface (``screens/setup.py``) consumes it; it was
extracted here so the classification lives in one tested place, independent of any view.

**Keying (plan 0047).** ``classify_schedule_error`` keys by EXACT equality on constants it
IMPORTS from their producers — ``task_com.MSG_*`` (the HRESULT-keyed, injective,
marker-guarded canonicals) and ``windows._MSG_*`` (the bounded elevation categories) — so the
copy can never drift from the message that reaches it, and a re-worded canonical moves its
branch here rather than silently changing what an admin reads. The ONE remaining substring
branch is the defensive access-denied fallback, which keys on
``messages.ACCESS_DENIED_MARKERS`` and deliberately shows NO Windows code: a fuzzy match must
not assert a status it may not have. Each HRESULT-keyed branch shows its code, recovered
through ``task_com.hresult_for`` — the ONE place the message↔code pairing is spelled.

**Copy rules.** Every branch's first sentence names the CAUSE, not the outcome: all of them
render under the same red "Couldn't schedule the nightly sync" headline, so an outcome-first
sentence repeats the headline and tells the admin nothing. Plain prose only (no
``**markdown**`` — the Flet ``HealthVerdictBanner``/``ErrorCard`` render ``detail`` as a plain
``ft.Text``, which would show literal asterisks); ``\\n\\n`` is allowed, and a checklist is
therefore spelled as ``\\n\\n``-separated paragraphs each opening with a bullet CHARACTER (see
``_GMSA_CHECKLIST``, plan 0049 S-4 — the one branch whose remedy is a list of things somebody
else must do). The vocabulary is the schedule section's own: *signed in / signed out*, controls
named ("Schedule nightly sync", the Convert page), never a direction ("below" is wrong — the
schedule readout renders ABOVE the result slot). No branch promises a fix the app cannot make:
where a district's security policy blocks the registration, no app-side change makes the
nightly sync run, and the copy says so.

**Security (I2).** The non-leak proof is MIXED, by construction:

* a SUBSTRING branch returns FIXED copy independent of ``msg``, so a secret riding in ``msg``
  cannot ride along;
* an EXACT-equality branch is unreachable unless ``msg`` IS the constant, so a secret cannot
  reach one at all;
* the unclassified fallback surfaces ``msg`` verbatim in a trailing details clause, which is
  safe because the producer owns having sanitized it — ``windows._sanitize_child_message``
  collapses anything carrying ``messages.SECRET_SENTINEL_PREFIX``, and ``task_com``'s boundary
  guard drops any Windows description carrying a foreign marker. This module does NOT
  re-sanitize and introduces no credential text of its own.

(The retired sanitization contract this docstring used to name — ``_clean_ps_stderr`` and
CLIXML de-wrapping — went with the PowerShell transport at plan 0041 S1b.)
"""

from __future__ import annotations

from src.scheduler.messages import ACCESS_DENIED_MARKERS
from src.scheduler.provisioning import ProvisionStep
from src.scheduler.task_com import (
    MSG_ACCESS_DENIED,
    MSG_ACCOUNT_INFO_NOT_SET,
    MSG_ACCOUNT_NOT_RECOGNIZED,
    MSG_COM_UNAVAILABLE,
    MSG_LOGON_FAILURE,
    MSG_NO_LOGON_SESSION,
    MSG_OPERATION_FAILED,
    PrincipalKind,
    format_hresult,
    hresult_for,
)
from src.scheduler.windows import (
    _MSG_ACCOUNT_NEEDS_PASSWORD,
    _MSG_CHILD_DETAIL_UNAVAILABLE,
    _MSG_CHILD_NO_DETAIL,
    _MSG_DIFFERENT_ACCOUNT,
    _MSG_ELEVATED_ACCESS_DENIED,
    _MSG_ELEVATED_SHELL_REQUIRED,
    _MSG_ELEVATION_LAUNCH_FAILED,
    _MSG_ELEVATION_NO_RESULT,
    _MSG_ELEVATION_TIMEOUT,
    _MSG_INSTALL_NOT_SHAREABLE,
    _MSG_OP_BUSY,
    _MSG_STILL_RUNNING,
    _MSG_UAC_DECLINED,
)
from src.ui_flet.setup_flow import (
    GMSA_PREREQUISITES,
    SCHEDULE_ACCOUNT_FIELD_LABEL,
    SCHEDULE_GMSA_TOGGLE_LABEL,
)

#: The prerequisite checklist as plain prose (plan 0049 S-4). The module's copy rules forbid
#: markdown — a Flet ``ErrorCard`` renders ``detail`` as a plain ``ft.Text``, so ``**bold**``
#: would show literal asterisks — and ``\n\n`` is the only break those rules sanction, so each
#: item is its own paragraph prefixed with a bullet CHARACTER rather than a list marker.
#: Built from :data:`~src.ui_flet.setup_flow.GMSA_PREREQUISITES`, never retyped: the Settings
#: disclosure renders the same tuple as tick rows, and an admin comparing the two must not find
#: two different lists.
_GMSA_CHECKLIST = "\n\n".join(f"• {item}" for item in GMSA_PREREQUISITES)


def _code(canonical: str) -> str:
    """ " (Windows code 0x…)" for a canonical — the ONE pairing, via the table's inverse.

    Never a hand-typed ``HR_*``: the code an admin quotes to their IT team has to be the one
    the log line carries, and ``hresult_for`` is the inverse of the single producer table.
    """
    return f" (Windows code {format_hresult(hresult_for(canonical))})"


def _carries_access_denied(msg: str) -> bool:
    """The defensive substring test — the marker list, imported from its owner."""
    lowered = msg.lower()
    return any(marker in lowered for marker in ACCESS_DENIED_MARKERS)


def classify_schedule_error(msg: str, elevated: bool, *, account_is_current: bool, kind: PrincipalKind) -> str:
    """Map a schedule failure message into a calm, actionable, cause-first message.

    Args:
        msg: The failure message ``register_task`` / ``delete_task`` returned — a
            ``task_com`` canonical, a ``windows._MSG_*`` elevation category, or an
            unmapped message carrying its own hex status. Already sanitized by the
            producer; safe to surface verbatim in the fallback's details clause.
        elevated: Whether the PARENT process runs with administrator rights
            (:func:`src.scheduler.windows.is_elevated`). It distinguishes an un-elevated
            access-denied (→ run as administrator) from an elevated one. It is NOT how a
            UAC-approved CHILD refusal is recognised: that arrives as its own canonical
            (``_MSG_ELEVATED_ACCESS_DENIED``), so provenance rides the message rather than
            the parent's token — otherwise an admin who already answered the prompt is told
            to answer it again, the loop SD60 ran on 2026-09-14.
        account_is_current: Whether the task's principal is the signed-in account. REQUIRED
            keyword, deliberately undefaulted: it selects personal-credential coaching (a
            Windows Hello PIN, a microsoft.com password) that is wrong — and misleading —
            for a service account. Today every call site passes ``True``; plan 0046-B passes
            the recorded principal and re-reads the ``False`` copy against the real field.
        kind: which :class:`~src.scheduler.task_com.PrincipalKind` the failed operation
            DECLARED. REQUIRED keyword, deliberately undefaulted, for the same reason
            ``account_is_current`` is (plan 0049 S-4): both of its non-MSA values coach a
            password, and a managed service account does not have one — so a defaulted kind
            would send a gMSA admin looking for a credential the directory holds. Note that
            ``account_is_current`` does not imply it: a gMSA is always foreign, but a foreign
            account is usually a password logon, so neither parameter can be derived from the
            other.

    Returns:
        A plain-language, cause-first message (plain prose — no markdown, so a Flet verdict
        banner renders it cleanly).
    """
    # 1. Self-elevation outcomes (D5) — exact canonical markers from the elevated path.
    # Checked first so a bounded category always wins over the generic copy below.
    if msg == _MSG_UAC_DECLINED:
        return "You declined the Windows permission prompt — nothing was changed."
    if msg == _MSG_ELEVATION_TIMEOUT:
        # HEDGED (honesty): a timeout is only reachable AFTER the prompt was accepted, and the
        # terminated child may already have created the schedule — never claim "before it was
        # answered" / "nothing was changed". The register flow already tried a read-back.
        return (
            "DistrictSync stopped waiting for the elevated request to finish — the nightly sync "
            "may or may not have been scheduled. Check the schedule status above, then schedule "
            "it again if needed."
        )
    if msg == _MSG_ELEVATION_NO_RESULT:
        return (
            "The permission prompt was accepted but we couldn't confirm the schedule change — "
            "check the schedule status above."
        )
    if msg == _MSG_DIFFERENT_ACCOUNT:
        # A8 (SD51, 2026-09-16): the OBSERVED fact leads and the cross-account mechanism is
        # named as the known trigger, not the only cause — the PermissionError rung this
        # message comes from also fires on a non-cross-account read refusal, and a flat causal
        # claim would send those admins hunting Windows accounts. A code reading, not a
        # reproduction (plan 0047's own grounding says so).
        return (
            "The elevated step couldn't read the request DistrictSync prepared under your account — "
            "that can happen when the administrator credentials typed at the prompt belong to a "
            "different account. Sign in to this computer with an administrator account and run "
            "DistrictSync from there, or schedule the nightly sync without the Windows password "
            "(it then runs only while you're signed in)."
        )
    if msg in (_MSG_OP_BUSY, _MSG_STILL_RUNNING):
        # DSYNC-119 review 2: another change holds the lock, or a direct change outran the wait. The canonical is
        # already the advice ("wait / check again"); anything added would invite the retry that races it.
        return msg
    if msg == _MSG_ELEVATED_SHELL_REQUIRED:
        # DSYNC-119: not elevated, and this session (remote PowerShell / SSH) cannot seal the request for the
        # prompt. The canonical already says what happened and what to do, in district-IT words.
        return msg
    if msg == _MSG_ELEVATION_LAUNCH_FAILED:
        return (
            "Windows couldn't show the permission prompt. Try again, or run DistrictSync as an "
            "administrator to schedule the nightly sync."
        )

    # 2. HRESULT-keyed, exact equality — the cause Windows named, plus its code.
    if msg == MSG_NO_LOGON_SESSION:
        # "Microsoft documents this when …", never "usually": the policy link is documented for
        # Task Scheduler's own UI (an archived 2012 page) and for another product, not for this
        # code path — a frequency word would hedge a provenance gap with N=0 observations. And
        # no promise of a retry: if the policy IS the cause, no app-side change makes it work.
        return (
            "Windows would not save the password for the nightly task, so it can't be scheduled to "
            "run while no one is signed in. Microsoft documents this when the security setting "
            "'Network access: Do not allow storage of passwords and credentials for network "
            "authentication' is switched on — a hardening setting your IT team controls; "
            "DistrictSync can't change it."
            "\n\n"
            "Send your IT team that setting's name and the code shown here; until it's resolved you "
            "can run the sync by hand from the Convert page. If someone stays signed in overnight, "
            "you can instead clear the Windows account password field above and choose Schedule "
            "nightly sync again — it will not run after a reboot with no one signed in."
            + _code(msg)
            # 0049 S-4: ONE appended sentence, and nothing above it touched. This is SD60's
            # actual branch (0x80070520 — the policy that forbids storing a task's password),
            # it is correct, and it is pinned in docs/partner/troubleshooting.md; a rewrite
            # would be a regression dressed as an improvement. A managed service account is
            # the one escape that does not need the policy lifted, because the directory holds
            # the credential and nothing is stored on this computer — so the option is named
            # here rather than left for the admin to discover.
            + "\n\n"
            + "If your IT team can provide a managed service account (a gMSA), that is the one "
            f"unattended option this policy does not block — tick '{SCHEDULE_GMSA_TOGGLE_LABEL}' "
            "in the Daily schedule section."
        )
    if msg == MSG_ACCOUNT_INFO_NOT_SET:
        # States the code's DOCUMENTED meaning and claims no cause — 0x8004130F's cause is not
        # documented anywhere, and it is emphatically not the password that was just typed.
        return (
            "Windows is missing the nightly task's own saved account details — this isn't about the "
            "password you typed. If a nightly schedule is listed above, choose Remove nightly sync, "
            "then Schedule nightly sync again; if it keeps failing, the Help page has our support "
            "contact." + _code(msg)
        )
    if msg == MSG_LOGON_FAILURE:
        lead = (
            "Windows rejected the user name or password. Enter your Windows account password — the "
            "one you use to sign in to this computer, not a Windows Hello PIN; for a Microsoft "
            "Account it's your microsoft.com password."
            if account_is_current
            else (
                "Windows rejected the user name or password for the account you entered. Check the "
                "account name and re-enter that account's password."
            )
        )
        return lead + (
            " If it's rejected again, stop rather than retry (repeated attempts can lock the account) "
            "and check with your IT team, quoting the code shown here." + _code(msg)
        )
    if msg == MSG_ACCOUNT_NOT_RECOGNIZED:
        # 0x80070534, MEASURED 2026-09-16 on our own COM path and DISTINCT from a wrong
        # password — so this branch exists precisely to stop a name typo being coached as a
        # credential problem. Windows' own description for it is the field locator
        # "(21,8):UserId:", which reads as a parser error to an admin.
        #
        # 0049 S-4 FORKS it on the kind rather than adding a canonical, and that is the
        # deliberate choice: this is where a mistyped gMSA name already lands (measured), the
        # gMSA failure taxonomy beyond it is UNMEASURED, and inventing canonicals for failures
        # nobody has seen is how a classifier acquires dead branches. The [HRESULT log anchor
        # carries whatever else a district hits.
        if kind is PrincipalKind.MANAGED_SERVICE_ACCOUNT:
            # NO "try again": retrying a name the directory does not know — or a computer the
            # account is not authorised for — changes nothing, and the three things that WOULD
            # change it are all somebody else's to do. So the copy is the one check the admin
            # CAN make (the name in the box), then the code and the checklist to hand over. It
            # says up front that we cannot tell which of the two causes it is, rather than
            # picking one and sending them down it.
            #
            # The code rides the FIRST paragraph, not the last: the checklist is a list, and
            # anything appended after its third bullet reads as part of that bullet.
            return (
                "Windows would not schedule the task as that managed service account — either the "
                "directory doesn't know the name, or this computer isn't set up to use the account. "
                "DistrictSync can't tell which from here. Check the name in the "
                f"'{SCHEDULE_ACCOUNT_FIELD_LABEL}' box first."
                + _code(msg)
                + "\n\n"
                + "Then send your IT team that code and the three things that have to be in place:"
                + "\n\n"
                + _GMSA_CHECKLIST
            )
        return (
            "Windows doesn't recognise that account name. Check the spelling in the "
            f"'{SCHEDULE_ACCOUNT_FIELD_LABEL}' box, and include the domain if the account has one — "
            "for example DOMAIN\\svc_districtsync. This is about the name, not the password." + _code(msg)
        )
    if msg == _MSG_INSTALL_NOT_SHAREABLE:
        # Our OWN pre-flight refusal (plan 0055 G0), so no code is shown. The Setup gate normally
        # refuses first; this is the gate/engine drift floor.
        return INSTALL_NOT_SHAREABLE_REFUSAL_COPY
    if msg == _MSG_ACCOUNT_NEEDS_PASSWORD:
        # Our OWN pre-flight refusal, not something Windows reported — so NO code is shown
        # (`hresult_for` returns None for it and the copy must not imply a Windows status).
        # B's Register gate refuses a foreign account with a blank password before dispatch, so
        # this is a gate/engine DRIFT FLOOR rather than the admin's normal route; classifying it
        # is still right — if the two comparisons ever diverge, the admin reads an actionable
        # sentence instead of "(Details: A password is required…)".
        return (
            "Scheduling the nightly sync for a different Windows account needs that account's "
            "password. Enter it in the Daily schedule section, then choose Schedule nightly sync "
            f"again — or clear the '{SCHEDULE_ACCOUNT_FIELD_LABEL}' box to run the sync as the "
            "account you're signed in with."
        )
    if msg == MSG_COM_UNAVAILABLE:
        # A frozen build that failed to bundle pywin32 — PERMANENT, so no retry is offered and
        # there is no HRESULT to show (nothing reached Windows).
        return (
            "This copy of DistrictSync can't reach Windows Task Scheduler, so the nightly sync can't "
            "be scheduled from here — you can still run conversions from the Convert page. The Help "
            "page has our support contact."
        )
    if msg == _MSG_ELEVATED_ACCESS_DENIED or (elevated and _carries_access_denied(msg)):
        # PROVENANCE wording, not a cause: there is no source for what causes an elevated
        # 0x80070005. All we can honestly say is what our own testing shows.
        opener = (
            "even after the permission prompt was approved"
            if msg == _MSG_ELEVATED_ACCESS_DENIED
            else "even though you're running as administrator"
        )
        # The code rides only the two EXACT identities: this branch is also the (defensive)
        # substring floor for an elevated caller, and a fuzzy match must not assert a status.
        exact = msg in (_MSG_ELEVATED_ACCESS_DENIED, MSG_ACCESS_DENIED)
        quoting = "the code shown here and the ERROR line" if exact else "the ERROR line"
        return (
            f"Something on this computer is likely blocking the schedule change {opener} — in our "
            "testing a wrong password reports a different message, not this one. Check with your IT "
            f"team, quoting {quoting} in DistrictSync's log file." + (_code(MSG_ACCESS_DENIED) if exact else "")
        )

    # 3. Substring, defensive, NO code — the un-elevated access-denied remedy. Byte-identical
    # to the copy this branch has always returned; MSG_ACCESS_DENIED with elevated=False also
    # lands here, since the remedy is the same whether the status was mapped or matched.
    if _carries_access_denied(msg):
        return (
            "Permission denied — right-click the application and choose Run as administrator, "
            "then try again. (Creating an unattended task needs administrator rights.)"
        )

    # 4. Everything else.
    return _unclassified_copy(msg)


#: A details clause that only repeats the lead is no detail at all — these three literals
#: carry no cause of their own, so the fallback shows them without the parenthetical. The
#: CODED generic (``"The schedule operation failed (0x…)."``) is a DIFFERENT string and keeps
#: its clause, because the code is the whole point of it.
_NO_DETAIL = frozenset({_MSG_CHILD_DETAIL_UNAVAILABLE, _MSG_CHILD_NO_DETAIL, MSG_OPERATION_FAILED})


def _unclassified_copy(msg: str) -> str:
    """The fallback, and the produced-vs-classified sweep's oracle.

    0035 W3b (T1 #2): lead with calm FIXED copy + a support path, and demote the raw
    (producer-sanitized) message to a trailing details clause — the admin reads a next step
    first, never a wall of technical text. Phrased "schedule change" (not "register") because
    Setup routes remove failures through this same classifier.

    Plan 0047 G4: the lead no longer says "Try again in a moment". A district whose security
    policy blocks the registration would wait forever; "You can try once more" offers the same
    cheap action without promising it helps.
    """
    lead = (
        "The schedule change didn't go through. You can try once more; if it fails again, "
        "the Help page has our support contact — include the detail shown here."
    )
    return lead if msg in _NO_DETAIL else f"{lead} (Details: {msg})"


# --------------------------------------------------------------------------- #
# Provisioning step ids (plan 0049 S-2b.1) — a SEPARATE classifier, on purpose. #
# --------------------------------------------------------------------------- #
#
# ``classify_schedule_error`` keys by EXACT equality, and ``ProvisionRefused.message`` is
# NOT a stable constant: its ``__init__`` interpolates the step, and optionally an icacls
# exit code and a rollback sentence, so ONE ``ProvisionStep.CREATE`` failure produces
# several different strings. Passing it to that function could therefore never match a
# branch — now, or after someone added one. The bounded STEP is the thing that is stable,
# so the step is what this classifier takes.
#
# Copy rules, beyond the ones the module docstring already sets:
#
# * **cause-first**, like every branch above it;
# * **never "try again" for a state retrying cannot fix.** An override still in place, a
#   pre-existing folder we may not adopt, a folder whose owner or permissions came out
#   wrong, a rollback that left a directory behind, a prune that did not complete — all of
#   those repeat identically forever, and an instruction to retry is how an admin spends an
#   afternoon. Those branches name the precondition or the person instead;
# * **no paths, no stderr, neither secret.** The step vocabulary exists precisely so a
#   refusal cannot carry a resolved path (which embeds an account name) or an ``icacls``
#   stderr line; re-introducing one in the COPY would give that back. The icacls exit code
#   travels separately, on ``ProvisionAttempt``, where support can quote it.
#
# Completeness is a TEST (``tests/test_ui_flet_setup_errors.py``), following
# ``launcher._MACHINE_SCOPE_CAUSES``: a new ``ProvisionStep`` with no copy is RED. The
# reflection sweep in that file does NOT cover this — it derives its producible set from
# ``task_com`` / ``windows`` / ``elevated_apply`` and would never see a new step id.
_PROVISION_STEP_COPY: dict[ProvisionStep, str] = {
    ProvisionStep.OVERRIDE: (
        "DistrictSync is running with a custom settings folder (the DISTRICTSYNC_DATA_DIR setting on this "
        "computer), and it will not move a computer's settings to a shared folder while that is in place — "
        "nothing was changed. Remove that setting, restart DistrictSync, then set the nightly sync up again."
    ),
    ProvisionStep.SOURCE: (
        "The elevated step was asked to copy settings from a different Windows account's folder than the one "
        "it found, so it stopped before changing anything. That happens when DistrictSync is started by one "
        "account and the Windows permission prompt is answered with another. Sign in to this computer as the "
        "administrator who will look after DistrictSync, and set the nightly sync up from there."
    ),
    ProvisionStep.PRINCIPAL: (
        "Windows didn't recognise the account you entered for the nightly sync, or wouldn't give it access to "
        "the shared settings folder — so the nightly sync wasn't scheduled. Check the account name, including "
        "its domain if it has one, then set the nightly sync up again."
    ),
    ProvisionStep.PRE_EXISTING: (
        "There is already a folder where this computer keeps shared DistrictSync settings, and it isn't one "
        "DistrictSync can safely use — so nothing was changed. DistrictSync will not adopt a folder it didn't "
        "create. An administrator needs to remove or repair that folder; the Help page has our support contact."
    ),
    ProvisionStep.PRE_EXISTING_UPDATER: (
        "There is already a folder where DistrictSync's updater keeps its state on this computer, and its owner or "
        "permissions aren't the ones DistrictSync expects — so nothing was changed. It holds no settings or run "
        "history. An administrator should check what is in it and who created it, then remove it."
    ),
    ProvisionStep.CREATE: (
        "Windows wouldn't create the shared settings folder on this computer, so nothing was changed. Security "
        "software sometimes blocks this. You can try once more; if it fails again, send your IT team the log "
        "file from the Help page."
    ),
    ProvisionStep.MIGRATE: (
        "This computer's existing DistrictSync settings couldn't be copied into the shared folder, so the move "
        "was stopped and your settings are untouched. You can try once more — a file that was open at the time "
        "is the usual reason; if it fails again, the Help page has our support contact."
    ),
    ProvisionStep.SECRET: (
        "The delivery password couldn't be saved into the shared folder, so the move was stopped and this "
        "computer is still keeping settings per Windows account. Open Delivery, enter the password again, then "
        "set the nightly sync up again."
    ),
    ProvisionStep.VERIFY: (
        "The shared settings folder was created, but its permissions didn't come out the way DistrictSync "
        "requires, so nothing was switched over. Something on this computer is altering new folders' "
        "permissions — send your IT team the log file from the Help page."
    ),
    ProvisionStep.COMMIT: (
        "The shared settings folder was ready, but Windows wouldn't record that this computer should use it — "
        "so DistrictSync is still keeping settings per Windows account and nothing was lost. Recording it "
        "needs administrator rights. You can try once more; if it fails again, the Help page has our support "
        "contact."
    ),
    ProvisionStep.ROLLBACK: (
        "Something went wrong part-way through, and the folder DistrictSync had just created couldn't be "
        "removed again. This computer is still keeping settings per Windows account. An administrator needs "
        "to delete that leftover folder before the nightly sync can be set up for a service account; the Help "
        "page has our support contact."
    ),
    ProvisionStep.GRANT: (
        "Windows wouldn't add your account to the shared settings folder's permissions, so DistrictSync still "
        "can't open it from this account. Ask an administrator of this computer to start DistrictSync once "
        "while signed in as you, or send them the log file from the Help page."
    ),
    ProvisionStep.DELETE: (
        "The nightly sync task couldn't be confirmed as removed, so the account it runs as still has access to "
        "this computer's shared settings folder. Check the schedule shown above, then choose Remove nightly "
        "sync again."
    ),
    ProvisionStep.PRUNE: (
        "The nightly sync was removed, but the account it used to run as still has access to this computer's "
        "shared settings folder. Nothing else changed, and the nightly sync really is gone. If that account "
        "shouldn't keep access, ask your IT team to remove it."
    ),
}


def classify_provision_step(step: ProvisionStep) -> str:
    """Map an elevated provisioning refusal's STEP into calm, cause-first, actionable prose.

    Separate from :func:`classify_schedule_error` because the two key on different things:
    that one matches whole canonical MESSAGES by exact equality, and a provisioning refusal
    has no stable message to match (see the comment above :data:`_PROVISION_STEP_COPY`).
    Taking the bounded step instead is also what keeps the interpolated message — which can
    carry an icacls exit code and a rollback clause — out of the admin-facing copy entirely.

    Total over :class:`~src.scheduler.provisioning.ProvisionStep`: an unknown value (only
    reachable if a member is added without copy, which the completeness test makes red)
    degrades to the generic schedule fallback rather than raising into a paint path.
    """
    copy = _PROVISION_STEP_COPY.get(step)
    if copy is None:
        return _unclassified_copy(str(getattr(step, "value", step)))
    return copy


# --------------------------------------------------------------------------- #
# DSYNC-33 — the managed service account did not resolve BEFORE the prompt     #
# --------------------------------------------------------------------------- #
# ``provision_session.request_provision`` resolves a gMSA name to a SID before it asks for the
# UAC prompt. Two sentences, because the two facts need different advice: ``ACCOUNT_NOT_FOUND``
# is the directory ANSWERING "no such account" (and even then hedged — an out-of-reach domain
# controller can answer the same way), ``ACCOUNT_LOOKUP_FAILED`` is the question never being
# answered, which must not be called a typo. Both say up front that nothing changed and no
# prompt was shown, and neither echoes the account name.
ACCOUNT_NOT_FOUND_COPY = (
    "Windows didn't recognise that managed service account, so nothing was changed and no permission "
    "prompt was shown. Check the name — the domain, a backslash, the account name and the trailing $ — "
    "and that it's a domain account rather than one on this computer. If the name is right, this "
    "computer may not be able to reach a domain controller right now; try again once it's on the "
    "domain network."
)
# --------------------------------------------------------------------------- #
# Plan 0055 G0 - a per-user installed copy cannot run as another account        #
# --------------------------------------------------------------------------- #
# ONE source for the Setup field note (before the press) and the refusal (after it, from the engine
# floor or the pre-prompt provisioning check). Names the fix that exists today: the machine-wide
# installer, the only Windows download since v3.32.0 (DSYNC-104/105 retired the single-file exe and
# the per-user Setup). Echoes no account and no path from this computer.
INSTALL_NOT_SHAREABLE_COPY = (
    "This copy of DistrictSync is installed for your Windows account only, so a different account "
    "can't run it and the nightly sync would never start. To run it as a service account or managed "
    "service account, install the machine-wide installer (DistrictSync.msi), which installs "
    "DistrictSync for every account on this computer, and schedule it from that copy."
)
INSTALL_NOT_SHAREABLE_REFUSAL_COPY = (
    INSTALL_NOT_SHAREABLE_COPY + " Nothing was changed and no permission prompt was shown."
)
ACCOUNT_LOOKUP_FAILED_COPY = (
    "Windows couldn't look up that managed service account right now — this computer may not be able "
    "to reach a domain controller. Nothing was changed and no permission prompt was shown. Try again "
    "once it's connected to the domain network; if it keeps happening, ask your IT team."
)
