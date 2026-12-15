"""The partner troubleshooting page quotes the schedule classifier — this ties it back (plan 0047 A2).

CLAUDE.md's testing conventions: *any literal copied out of ``src/`` into a standalone
script/CI/doc needs a parity test tying it back*. `docs/partner/troubleshooting.md` tells a
district admin which on-screen sentence they are looking at and what to do about it — so a
sentence the app has since reworded sends them hunting for text that no longer exists. That
is not hypothetical here: the bullet this slice replaced reproduced the PIN / microsoft.com /
"Log on as a batch job" coaching from a classifier branch the PowerShell transport took with
it at plan 0041 S1b, and it sat there wrong for months with every gate green.

Pinned in BOTH directions, per the declared-gap discipline in
``docs/developer/testing.md`` and the shape of
``tests/test_creator_doc_copy_parity.py``:

* every string a doc is DECLARED to quote must be present in it verbatim — so rewording a
  classifier branch and not touching the docs is red;
* every string a doc is declared NOT to quote must be ABSENT from it — so quoting the copy in
  a new doc without registering it here is also red, instead of arriving unpinned.

**The one structural adaptation from the precedent:** that test diffs bound module-level
constants. The classifier's copy is built by f-string interpolation and concatenation INSIDE
branches, so there is no constant to import for most of it. Each pinned string is therefore
declared here and then proved against the PRODUCER — ``classify_schedule_error``'s own return
value for the canonical that produces it — so a declared quote can never drift away from the
app even though it is spelled in this file. Two rows are genuinely derived instead: the policy
HRESULT (``format_hresult(HR_NO_SUCH_LOGON_SESSION)``) and the log-line anchor (the ``[HRESULT
`` prefix of ``windows._FAIL_LOG_FORMAT``), which is the one thing the doc tells an admin to
grep ``etl_tool.log`` for.

**Plan 0053 S4 added a second family** — the words an admin sees when a run LEFT A FILE OUT
(the PARTIAL headlines and Run History labels, proved against ``failure_copy.partial_copy`` and
``run_history.to_run_row``) plus the ``ENTITY NOT BUILT`` log anchor, derived from
``pipeline._ENTITY_NOT_BUILT_LOG_FORMAT`` — all quoted by the troubleshooting page's "Family
contacts weren't included" section.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from pathlib import Path

import pytest

from src.config.app_config import AppConfig
from src.etl import pipeline
from src.etl.errors import EmptyRequiredOutputError, IncompleteInputError, RunErrorCategory
from src.etl.outcomes import OUTCOMES_RECORD_KEY, EntityOutcome, OutcomeNote, OutcomeReason, outcomes_to_record
from src.etl.transformers.enrollments import COTEACHERS_LEFT_OUT_LOG_ANCHOR
from src.etl.transformers.required_values import REQUIRED_VALUES_LOG_ANCHOR
from src.scheduler import provision_session, windows
from src.scheduler.schedule_check import CheckVerdict, ScheduleCheck
from src.scheduler.task_com import (
    HR_NO_SUCH_LOGON_SESSION,
    MSG_ACCOUNT_INFO_NOT_SET,
    MSG_ACCOUNT_NOT_RECOGNIZED,
    MSG_COM_UNAVAILABLE,
    MSG_LOGON_FAILURE,
    MSG_NO_LOGON_SESSION,
    PrincipalKind,
    format_hresult,
)
from src.scheduler.windows import ScheduleReadback
from src.ui_flet.components import COPY_DETAILS_LABEL, OPEN_LOG_FOLDER_LABEL
from src.ui_flet.failure_copy import error_card_copy, partial_copy
from src.ui_flet.home_status import MACHINE_SCOPE_LINE_LEAD, derive_home_status, machine_scope_line
from src.ui_flet.run_history import derive_history_banner, to_run_row
from src.ui_flet.schedule_check_copy import check_band
from src.ui_flet.schedule_status import WINDOWS_REPORTED_PROBLEM_HEADLINE, derive_schedule_status, last_run_line
from src.ui_flet.screens.setup import _REGISTER_REFUSED_HEADLINE
from src.ui_flet.setup_errors import classify_schedule_error
from src.ui_flet.setup_flow import GMSA_IT_DOC_TITLE, GMSA_PREREQUISITES
from src.utils.diagnostics import SCOPE_PER_USER, SCOPE_SHARED

_REPO_ROOT = Path(__file__).resolve().parents[1]
_TROUBLESHOOTING = "docs/partner/troubleshooting.md"
_HEADLESS = "docs/partner/headless-sftp-setup.md"
_INSTALLATION = "docs/partner/installation.md"
#: Plan 0049 S-4's hand-to-IT page. It exists so a district can send ONE page to whoever
#: administers their directory instead of reconstructing three prerequisites from a UI
#: checklist — which makes it a doc whose copy has to stay tied to the app's.
_GMSA = "docs/partner/managed-service-accounts.md"

#: The ``[HRESULT `` grep anchor, DERIVED from the one failure-log format string rather than
#: retyped — the doc tells an admin to search ``etl_tool.log`` for exactly this.
_LOG_ANCHOR = "[" + windows._FAIL_LOG_FORMAT.split("[", 1)[1].split("%", 1)[0]

#: The policy code, DERIVED through the same formatter the classifier and the log line use.
_POLICY_CODE = format_hresult(HR_NO_SUCH_LOGON_SESSION)

#: Plan 0053 S4. The ``ENTITY NOT BUILT`` grep anchor, DERIVED from the one log format the
#: entity bulkhead writes — the troubleshooting page tells an admin to search the log for it.
_NOT_BUILT_ANCHOR = pipeline._ENTITY_NOT_BUILT_LOG_FORMAT.split(" [", 1)[0]

#: Owner decisions 2026-09-28 (plan 0053 S13c). The two grep anchors of a stopped night — the
#: input gate's and the empty-output stop's — DERIVED from their one log format each; the
#: troubleshooting page's "The sync stopped" section tells an admin to search for them.
_INPUT_STOP_ANCHOR = pipeline._REQUIRED_INPUT_UNUSABLE_LOG_FORMAT.split(" —", 1)[0]
_OUTPUT_STOP_ANCHOR = pipeline._REQUIRED_OUTPUT_EMPTY_LOG_FORMAT.split(" [", 1)[0]

#: The PARTIAL run the "Family contacts weren't included" section describes: Family left out
#: for a missing column, everything else built.
_FAMILY_LEFT_OUT = (EntityOutcome.failed("Family", OutcomeReason.MISSING_SOURCE_COLUMN),)


#: A record each S13c stop writes: the input gate stopped Classes for its one missing file, and
#: the empty-output stop recorded Classes EMPTY — the outcome shapes the pipeline records.
_INPUT_STOP_RECORD = {
    "status": "failed",
    "error_category": RunErrorCategory.INCOMPLETE_INPUT.value,
    "timestamp": "2026-09-28T02:00:00",
    OUTCOMES_RECORD_KEY: outcomes_to_record(
        (
            dataclasses.replace(
                EntityOutcome.failed("Classes", OutcomeReason.MISSING_SOURCE_FILE), file_label="StudentSchedule.txt"
            ),
        )
    ),
}
_EMPTY_STOP_RECORD = {
    "status": "failed",
    "error_category": RunErrorCategory.EMPTY_REQUIRED_OUTPUT.value,
    "timestamp": "2026-09-28T02:00:00",
    OUTCOMES_RECORD_KEY: outcomes_to_record((EntityOutcome.empty("Classes", OutcomeReason.NO_ROWS_AFTER_TRANSFORM),)),
}
_STOP_CONFIG = AppConfig(input_dir="/in", output_dir="/out", sis_type="myedbc", schedule_registered=True)
# Owner rulings 2026-09-30: an attendance-only night without absences (a SUCCESS that sent nothing —
# timestamped NOW, or Home would call it stale), and blended matching stopped by ClassInformation's
# missing school (the column NAMED on the record).
_NOTHING_TO_SEND_RECORD = {
    "status": "success",
    "error_category": RunErrorCategory.NONE.value,
    "sis_type": "sd51attendance",
    "timestamp": datetime.now().isoformat(timespec="seconds"),
    OUTCOMES_RECORD_KEY: outcomes_to_record(
        (EntityOutcome.empty("StudentAttendance", OutcomeReason.SOURCE_FILES_EMPTY),)
    ),
}
_SCHOOL_STOP_RECORD = {
    "status": "failed",
    "error_category": RunErrorCategory.SOURCE_SCHEMA.value,
    "timestamp": "2026-09-30T02:00:00",
    OUTCOMES_RECORD_KEY: outcomes_to_record(
        (
            dataclasses.replace(
                EntityOutcome.failed("Classes", OutcomeReason.MISSING_SOURCE_COLUMN), labels=("School Number",)
            ),
            EntityOutcome.not_run("Enrollments"),
        )
    ),
}


#: Plan 0053 S13d — "Some students, staff, … were left out": a BUILT Staff that left out rows
#: missing a value SpacesEDU requires (its WARNING-tier note), everything else built.
_STAFF_LEFT_OUT = (
    EntityOutcome.built("Students", 5),
    EntityOutcome.built("Staff", 4, notes=((OutcomeNote.STAFF_EXCLUDED_REQUIRED_VALUE, 2),)),
)


#: Plan 0053 S13e — "Some co-teachers were left out": a BUILT Enrollments carrying the co-teacher
#: note (a missing co-teacher column, or — owner ruling 2026-09-30 — a missing Class Information file
#: on a config whose blended detection is off), everything else built.
_COTEACHERS_LEFT_OUT = (
    EntityOutcome.built("Students", 5),
    EntityOutcome.built("Enrollments", 7, notes=((OutcomeNote.COTEACHER_SOURCE_UNUSABLE, 1),)),
)


def _stopped_home(record: dict):
    """Home's verdict for ``record`` — through the real derivation."""
    return derive_home_status([record], _STOP_CONFIG)


def _stopped_history(record: dict):
    """Run History's banner for ``record`` — through the real derivation."""
    return derive_history_banner([record], _STOP_CONFIG)


def _partial_row_label(*, delivered: bool, outcomes: tuple = ()) -> str:
    """The Run History row label for that run — through the real row mapper."""
    record = {
        "status": "success",
        "error_category": "none",
        "sftp_attempted": delivered,
        "sftp_ok": delivered,
        "entity_outcomes": outcomes_to_record(
            outcomes or (EntityOutcome.built("Students", 5), *_FAMILY_LEFT_OUT, EntityOutcome.built("Classes", 2))
        ),
    }
    return to_run_row(record, prior_build=None).status_label


#: DSYNC-32 — the SD60 shape: a gMSA nightly on a machine-scoped install, firing after the newest
#: record, with Windows' logon-failure result. The "Registered, but the nightly never runs" section
#: tells an admin which words on Home and Setup mean this, so each is proved against the derivation.
_SD60_STATUS = derive_schedule_status(
    ScheduleReadback(
        found=True, next_run="2026-10-24T03:00:00", last_run="2026-10-23T03:00:00", last_result=0x8007052E
    ),
    hint_registered=True,
    latest_record_ts="2026-10-20T03:00:00",
    foreign_account="SD60\\svc$",
    shared_records=True,
)


#: DSYNC-33 — the check the gMSA page's "The check DistrictSync runs when you schedule" section
#: walks through: its three band headlines (proved against the band builder for a real result of
#: each kind), the pre-UAC refusal's headline, and the check's one log line's opening words,
#: DERIVED from the one format string that writes it.
_CHECK_LOG_ANCHOR = provision_session.CHECK_LOG_FORMAT.split(" %s", 1)[0]


def _check_headline(verdict: CheckVerdict) -> str:
    return check_band(ScheduleCheck(verdict, 0x8007052E), task_name="DistrictSync_Daily").headline


#: name -> (the quoted string, the classifier output it must also appear in). ``None`` as the
#: producer means the string is its own producer (a module constant, or a derived value).
_PINNED: dict[str, tuple[str, str | None]] = {
    "credential_headline": (
        "Windows rejected the user name or password",
        classify_schedule_error(MSG_LOGON_FAILURE, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    "elevated_refusal_headline": (
        "Something on this computer is likely blocking the schedule change even after the "
        "permission prompt was approved",
        classify_schedule_error(
            windows._MSG_ELEVATED_ACCESS_DENIED, False, account_is_current=True, kind=PrincipalKind.PASSWORD
        ),
    ),
    "account_info_headline": (
        "Windows is missing the nightly task's own saved account details",
        classify_schedule_error(MSG_ACCOUNT_INFO_NOT_SET, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    "com_unavailable_headline": (
        "This copy of DistrictSync can't reach Windows Task Scheduler",
        classify_schedule_error(MSG_COM_UNAVAILABLE, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    "policy_headline": (
        "Windows would not save the password for the nightly task",
        classify_schedule_error(MSG_NO_LOGON_SESSION, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    "policy_setting_name": (
        "Network access: Do not allow storage of passwords and credentials for network authentication",
        classify_schedule_error(MSG_NO_LOGON_SESSION, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    "policy_code": (
        _POLICY_CODE,
        classify_schedule_error(MSG_NO_LOGON_SESSION, False, account_is_current=True, kind=PrincipalKind.PASSWORD),
    ),
    # The doc must quote what the ADMIN SEES, not the engine constant that selects it:
    # `windows._MSG_DIFFERENT_ACCOUNT` is internal and never rendered, so pinning it tied the
    # doc to a string the classifier could stop producing without this test noticing. Pinning
    # the shipped lead WITH its producer is what makes the row bidirectional.
    "different_account_lead": (
        "The elevated step couldn't read the request DistrictSync prepared under your account",
        classify_schedule_error(
            windows._MSG_DIFFERENT_ACCOUNT, False, account_is_current=True, kind=PrincipalKind.PASSWORD
        ),
    ),
    "log_anchor": (_LOG_ANCHOR, None),
    # Plan 0049 S-4. The managed-service-account arm of MSG_ACCOUNT_NOT_RECOGNIZED — a FORK of
    # an existing branch rather than a new canonical, because 0x80070534 is where a mistyped
    # gMSA name already lands (measured) and the rest of that failure taxonomy is unmeasured.
    # Pinned on the LEAD, not on the checklist: the three prerequisites are proved separately
    # (see ``test_the_it_prerequisites_are_the_apps_own_list``) because one of them contains a
    # phrase ``_RETIRED_PHRASES`` still — correctly — bans from the failure page.
    "msa_headline": (
        "Windows would not schedule the task as that managed service account",
        classify_schedule_error(
            MSG_ACCOUNT_NOT_RECOGNIZED,
            False,
            account_is_current=False,
            kind=PrincipalKind.MANAGED_SERVICE_ACCOUNT,
        ),
    ),
    # The hand-to-IT page's own title, which the Settings disclosure tells an admin to ask for
    # by name. A document nobody can find under the name the app gave them is worse than no
    # reference at all, so the title is a shipped string and is pinned like one.
    "gmsa_doc_title": (GMSA_IT_DOC_TITLE, None),
    # Plan 0049. The service-account guide now opens by telling an admin to READ these three
    # strings off the app to decide whether they still need the manual ``--sftp-configure``
    # step. That decision's wrong answer is SILENT — delivery simply stops and nothing alarms
    # — so a reworded string here is not cosmetic drift, it is a district losing its nightly
    # upload with no signal. Proved against the real renderer, not against a second copy.
    "machine_scope_lead": (
        MACHINE_SCOPE_LINE_LEAD,
        machine_scope_line(machine_scope=True, provisioned_by="", provisioned_at=""),
    ),
    "diagnose_scope_shared": (SCOPE_SHARED, None),
    "diagnose_scope_per_user": (SCOPE_PER_USER, None),
    # Plan 0053 S4 — "Family contacts weren't included": the page tells an admin which on-screen
    # words mean a run left a file out, so each is proved against the renderer that paints it.
    "partial_headline_delivered": (
        "Your roster synced without family contacts",
        partial_copy(_FAMILY_LEFT_OUT, delivered=True)[0],
    ),
    "partial_headline_completed": (
        "Your sync completed without family contacts",
        partial_copy(_FAMILY_LEFT_OUT, delivered=False)[0],
    ),
    "partial_row_delivered": ("Delivered · 1 file skipped", _partial_row_label(delivered=True)),
    "partial_row_completed": ("Completed · 1 file skipped", _partial_row_label(delivered=False)),
    "entity_not_built_anchor": (_NOT_BUILT_ANCHOR, None),
    # Plan 0053 S13c — "The sync stopped: a file is missing or came out empty": the words each
    # surface paints for the two stops the owner added on 2026-09-28, each proved against the
    # renderer that paints it — Home's and Run History's headlines (which do NOT change with the
    # category) and the named DETAIL they carry, through the real derivations over a record the
    # input gate / empty-output stop writes; and the category HEADLINES, which only Convert's
    # error card shows, through `error_card_copy` over the raised error — plus the two log
    # anchors the section sends an admin to.
    "home_failed_headline": ("Last sync failed", _stopped_home(_INPUT_STOP_RECORD).headline),
    "history_failed_headline": ("Your last sync failed", _stopped_history(_INPUT_STOP_RECORD).headline),
    "input_stop_detail": (
        "“StudentSchedule.txt” is missing from the input folder or has no rows",
        _stopped_home(_INPUT_STOP_RECORD).detail,
    ),
    "empty_output_detail": (
        "This district's sync built no classes from its export",
        _stopped_history(_EMPTY_STOP_RECORD).detail,
    ),
    "input_stop_headline": (
        "A file your sync needs is missing or empty",
        error_card_copy(
            IncompleteInputError("x", missing=("StudentSchedule.txt",), empty=(), named=("StudentSchedule.txt",)),
            delivery_requested=False,
        )[0],
    ),
    "empty_output_headline": (
        "No classes came out of your export",
        error_card_copy(
            EmptyRequiredOutputError("x", entity="Classes", required_values_left_out=False), delivery_requested=False
        )[0],
    ),
    "nothing_to_send_detail": (
        "No absences were recorded, so there was nothing to send",
        derive_home_status(
            [_NOTHING_TO_SEND_RECORD], AppConfig(sis_type="sd51attendance", setup_completed=True)
        ).detail,
    ),
    "school_number_detail": (
        "One of your MyEd BC extract files is missing the column “School Number”",
        _stopped_home(_SCHOOL_STOP_RECORD).detail,
    ),
    "required_input_anchor": (_INPUT_STOP_ANCHOR, None),
    "required_output_anchor": (_OUTPUT_STOP_ANCHOR, None),
    # Plan 0053 S13d — "Some students, staff, family contacts, classes or enrollments were left
    # out": the amber headline and Run History label of a run that left rows out for a missing
    # required value, the headline Convert's card shows when EVERY row was left out (a stop), and
    # the rule's grep anchor — each proved against the renderer that paints it.
    "required_values_headline_delivered": (
        "Your roster synced without some staff",
        partial_copy(_STAFF_LEFT_OUT[1:], delivered=True)[0],
    ),
    "required_values_headline_completed": (
        "Your sync completed without some staff",
        partial_copy(_STAFF_LEFT_OUT[1:], delivered=False)[0],
    ),
    "required_values_row_delivered": (
        "Delivered · staff missing required values left out",
        _partial_row_label(delivered=True, outcomes=_STAFF_LEFT_OUT),
    ),
    "required_values_stop_headline": (
        "No staff records could be sent",
        error_card_copy(
            EmptyRequiredOutputError("x", entity="Staff", required_values_left_out=True), delivery_requested=False
        )[0],
    ),
    "required_values_anchor": (REQUIRED_VALUES_LOG_ANCHOR, None),
    # Plan 0053 S13e — "Some co-teachers were left out": the amber headline and Run History label of
    # a run whose Enrollments left co-teachers out (the column case, and since owner ruling 2026-09-30
    # the missing-file case on a blended-off config — SD45 every night), and the log anchor both
    # co-teacher warnings open with — each proved against what paints or logs it.
    "coteacher_headline_delivered": (
        "Your roster synced without some co-teachers",
        partial_copy(_COTEACHERS_LEFT_OUT[1:], delivered=True)[0],
    ),
    "coteacher_row_delivered": (
        "Delivered · co-teachers left out",
        _partial_row_label(delivered=True, outcomes=_COTEACHERS_LEFT_OUT),
    ),
    "coteacher_anchor": (COTEACHERS_LEFT_OUT_LOG_ANCHOR, None),
    # DSYNC-32 — "Registered, but the nightly never runs": the Home headline, the Setup line's
    # lead and the two log-action labels the gMSA page sends an admin to.
    "nightly_windows_problem_headline": (WINDOWS_REPORTED_PROBLEM_HEADLINE, _SD60_STATUS.headline),
    "nightly_last_ran_lead": ("Windows last ran this task", last_run_line(_SD60_STATUS) or ""),
    "copy_details_label": (COPY_DETAILS_LABEL, None),
    "open_log_folder_label": (OPEN_LOG_FOLDER_LABEL, None),
    # DSYNC-33 — the schedule check. Each headline is proved against the band a REAL result of that
    # kind produces, so the page's three-row table cannot drift from what Setup and Home paint.
    "check_ok_headline": (
        "Windows started DistrictSync as the nightly sync's account",
        _check_headline(CheckVerdict.OK),
    ),
    "check_failed_headline": (
        "Windows couldn't start DistrictSync as that account",
        _check_headline(CheckVerdict.LOGON_FAILURE),
    ),
    "check_inconclusive_headline": (
        "DistrictSync couldn't finish checking the nightly sync",
        _check_headline(CheckVerdict.TIMEOUT),
    ),
    "check_lookup_refused_headline": ("We didn't make that change", _REGISTER_REFUSED_HEADLINE),
    "check_log_anchor": (_CHECK_LOG_ANCHOR, None),
}

#: doc -> the strings that doc is DECLARED to quote. Anything not listed must be ABSENT.
#: The empty declarations are deliberate and load-bearing: they are what makes a NEW quote in
#: a doc that has none today go red instead of arriving unpinned.
#: The plan-0049 family: strings an admin READS OFF THE APP to decide which kind of install
#: they have. They belong to the two install/service-account guides, not to the failure page.
_SCOPE_PINS: frozenset[str] = frozenset({"machine_scope_lead", "diagnose_scope_shared", "diagnose_scope_per_user"})
#: DSYNC-32: the run-time diagnosis family. It belongs to the hand-to-IT gMSA page, whose new
#: section walks a nightly that registered but never ran — not to the registration-failure page.
_NIGHTLY_RUN_PINS: frozenset[str] = frozenset(
    {"nightly_windows_problem_headline", "nightly_last_ran_lead", "copy_details_label", "open_log_folder_label"}
)
#: DSYNC-33: the schedule-check family. It belongs to the hand-to-IT gMSA page (the CHANGELOG names
#: the failure headline), not to the registration-failure page.
_SCHEDULE_CHECK_PINS: frozenset[str] = frozenset(
    {
        "check_ok_headline",
        "check_failed_headline",
        "check_inconclusive_headline",
        "check_lookup_refused_headline",
        "check_log_anchor",
    }
)

_DOC_QUOTES: dict[str, frozenset[str]] = {
    # Everything EXCEPT the scope family: the troubleshooting page is about schedule FAILURES,
    # and this row deliberately stays "all of them" for that family so a new classifier quote
    # lands pinned by default rather than arriving unnoticed.
    _TROUBLESHOOTING: frozenset(_PINNED) - _SCOPE_PINS - _NIGHTLY_RUN_PINS - _SCHEDULE_CHECK_PINS,
    # The developer docs describe the log line's shape, so they legitimately carry the anchor.
    # Plan 0053 S15 moved both of CLAUDE.md's log-line descriptions out VERBATIM — the
    # `windows.py` bullet into the scheduler guide, the gMSA (S-4) span into the machine-scope
    # guide — so those two carry the anchor now and CLAUDE.md declares nothing. The other four
    # new developer guides are registered EMPTY, so a quote pasted into one arrives red.
    "CLAUDE.md": frozenset(),
    "docs/developer/scheduler.md": frozenset({"log_anchor"}),
    "docs/developer/machine-scope.md": frozenset({"log_anchor"}),
    "docs/developer/ui-surfaces.md": frozenset(),
    "docs/developer/self-service-mappings.md": frozenset(),
    "docs/developer/configuration-reference.md": frozenset(),
    "docs/developer/etl-internals.md": frozenset(),
    # The rule text abridged out of CLAUDE.md when the dev harness was removed.
    "docs/developer/architecture-notes.md": frozenset(),
    # Plan 0049 S-2b: the service-account guide leads with "which kind of install is this?",
    # and Step 4 of the install guide explains the line. Both quote the app verbatim.
    _HEADLESS: _SCOPE_PINS,
    _INSTALLATION: _SCOPE_PINS,
    # Plan 0049 S-4: the hand-to-IT page opens with its own title, names the failure an admin
    # will see, and explains the storage policy that pushes a district here in the first place
    # — so it legitimately carries the policy family and the MSA lead, and nothing else.
    # DSYNC-32 adds the run-time diagnosis family for its "Registered, but the nightly never runs"
    # section (and pins the "Open log folder" label its failure section already named).
    # DSYNC-33 adds the schedule-check family for its "The check DistrictSync runs when you
    # schedule" section.
    _GMSA: frozenset({"gmsa_doc_title", "msa_headline", "policy_headline", "policy_setting_name", "policy_code"})
    | _NIGHTLY_RUN_PINS
    | _SCHEDULE_CHECK_PINS,
    # The release notes announce the line by name (but not the terminal report's two scope
    # words). Plan 0049 S-4 adds two: the entry names the hand-to-IT page so a district can
    # ask for it, and quotes the policy CODE so an admin can recognise their own situation
    # from the release notes. It still carries no failure sentence.
    # Plan 0053 S13c's entry quotes the two headlines a stopped night shows, so a district can
    # recognise it from the release notes (no log anchor, no failure sentence).
    # It also names the "Open log folder" button (an older entry), pinned since DSYNC-32.
    "CHANGELOG.md": frozenset(
        {
            "machine_scope_lead",
            "gmsa_doc_title",
            "policy_code",
            "input_stop_headline",
            "empty_output_headline",
            "open_log_folder_label",
            # DSYNC-33: the entry names the failure band a district will see.
            "check_failed_headline",
        }
    ),
    "docs/partner/faq.md": frozenset(),
    # Plan 0055 R1: the IT deployment guide quotes the machine-wide setup and update copy (its own parity test,
    # tests/test_it_deployment_doc_parity.py), and none of the schedule-failure family.
    "docs/partner/it-deployment.md": frozenset(),
    "docs/partner/help-centre-myedbc-districtsync-guide.md": frozenset(),
}

#: Retired with the PowerShell-era classifier branch (plan 0041 S1b) and with plan 0046's A7
#: finding that the coaching is wrong against a service account. AC A2.7: none may survive in
#: the partner page. Fixed literals, not constants — which is exactly why the doc had to be
#: checked by hand until now.
#:
#: **Plan 0049 S-4 narrowed one of them, and deliberately did not weaken this sweep.**
#: ``setup_flow.GMSA_PREREQUISITES`` now spells "Log on as a batch job" as a PREREQUISITE an
#: IT team must satisfy for a managed service account — a different claim from the retired
#: coaching, which told an admin on the PASSWORD path to go and grant it as if that were the
#: fix. The failure page still may not carry it: the prerequisites are single-sourced in the
#: Settings disclosure and in ``_GMSA``, and the failure page links to that page instead. So
#: the phrase stays banned here and the list stays proved THERE
#: (``test_the_it_prerequisites_are_the_apps_own_list``).
_RETIRED_PHRASES: tuple[str, ...] = ("PIN", "microsoft.com", "Log on as a batch job")


def _doc_text(relative: str) -> str:
    path = _REPO_ROOT / relative
    assert path.is_file(), f"{relative} is missing — this pin is watching a file that moved"
    return path.read_text(encoding="utf-8")


def test_the_pinned_set_is_the_one_this_test_was_written_for() -> None:
    """Non-vacuity: every pinned string must be a usable literal, and every declaration must
    name a string this table holds. A renamed or emptied entry would silently drop out of the
    tables below and make every row underneath assert nothing at all."""
    assert _PINNED, "the pin table is empty — every row below would pass vacuously"
    for name, (quote, _producer) in _PINNED.items():
        assert isinstance(quote, str) and quote.strip(), f"{name} is not a usable copy literal"
    for relative, declared in _DOC_QUOTES.items():
        assert declared <= set(_PINNED), f"{relative} declares a string this pin does not hold"


def test_the_derived_rows_are_really_derived() -> None:
    """The rows nothing hand-types: the two log anchors and the policy code."""
    assert _LOG_ANCHOR == "[HRESULT ", f"the failure-log format moved — the anchor now reads {_LOG_ANCHOR!r}"
    assert _LOG_ANCHOR in windows._FAIL_LOG_FORMAT
    assert _POLICY_CODE == "0x80070520", f"HR_NO_SUCH_LOGON_SESSION now formats as {_POLICY_CODE}"
    assert _NOT_BUILT_ANCHOR == "ENTITY NOT BUILT", f"the bulkhead's log line now opens {_NOT_BUILT_ANCHOR!r}"
    assert _INPUT_STOP_ANCHOR == "REQUIRED INPUT UNUSABLE", f"the input gate's line now opens {_INPUT_STOP_ANCHOR!r}"
    assert _OUTPUT_STOP_ANCHOR == "REQUIRED OUTPUT EMPTY", f"the empty-output line now opens {_OUTPUT_STOP_ANCHOR!r}"
    assert REQUIRED_VALUES_LOG_ANCHOR == "REQUIRED VALUES MISSING", "the required-value rule's line moved"
    assert COTEACHERS_LEFT_OUT_LOG_ANCHOR == "CO-TEACHERS LEFT OUT", "the co-teacher warnings' anchor moved"
    assert _CHECK_LOG_ANCHOR == "Schedule check after registration:", (
        f"the check's log line now opens {_CHECK_LOG_ANCHOR!r}"
    )


def test_the_stop_anchors_are_what_the_pipeline_really_logs(caplog) -> None:
    """The twin for the two derived S13c anchors: the input gate and the empty-output stop log
    THROUGH their formats, so the troubleshooting page's search terms find real lines."""
    import logging

    import pandas as pd

    from src.etl.errors import EmptyRequiredOutputError, IncompleteInputError
    from src.etl.outcomes import OutcomeLedger

    mappings = {"Students": {"source_files": {"p": "Students.txt"}, "field_map": {"Out": "c"}}}
    gc = {"academic_start_month_day": "09-01", "academic_end_month_day": "06-30"}
    with caplog.at_level(logging.ERROR, logger="src.etl.pipeline"):
        with pytest.raises(IncompleteInputError):
            pipeline.check_required_inputs(
                mappings,
                {"Students.txt": pd.DataFrame()},
                absent={"Students.txt"},
                ledger=OutcomeLedger(["Students"]),
                global_config=gc,
            )
        with pytest.raises(EmptyRequiredOutputError):
            pipeline.run_transform({"Students.txt": pd.DataFrame()}, mappings, gc, ledger=OutcomeLedger(["Students"]))
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith(_INPUT_STOP_ANCHOR + " —") for m in messages)
    assert any(m.startswith(f"{_OUTPUT_STOP_ANCHOR} [Students]") for m in messages)


def test_the_required_values_anchor_is_what_the_rule_really_logs(caplog) -> None:
    """The twin for the derived S13d anchor: the rule logs THROUGH it, so the troubleshooting
    page's search term finds a real line (and the line opens with the file it counts)."""
    import logging

    import pandas as pd

    from src.etl.transformers.context import TransformContext
    from src.etl.transformers.required_values import leave_out_rows_missing_required_values

    frame = pd.DataFrame(
        {
            "User ID": ["T1", "T2"],
            "First Name": ["a", "b"],
            "Last Name": ["a", "b"],
            "Email": ["a@example.org", ""],
            "Role": ["teacher", "teacher"],
            "School ID": ["1", "1"],
        }
    )
    with caplog.at_level(logging.WARNING):
        leave_out_rows_missing_required_values(frame, "Staff", TransformContext(), id_column=None)
    assert any(r.getMessage().startswith(f"[Staff] {REQUIRED_VALUES_LOG_ANCHOR} —") for r in caplog.records)


def test_the_coteacher_anchor_is_what_both_coteacher_warnings_really_log(caplog) -> None:
    """The twin for the S13e anchor: BOTH co-teacher warnings — a missing co-teacher column, and a
    missing or row-less Class Information file on a config whose blended detection is off — log
    THROUGH it, so the troubleshooting page's search term finds either line."""
    import logging

    import pandas as pd

    from src.etl.transformers.context import ClassArtifacts, TransformContext
    from src.etl.transformers.enrollments import EnrollmentTransformer

    def _context(class_info: pd.DataFrame, raw: dict, mappings: dict) -> TransformContext:
        ctx = TransformContext(school_year=2026, raw_data=raw, entity_mappings=mappings)
        ctx.class_artifacts = ClassArtifacts(
            homeroom_classes_df=pd.DataFrame(),
            class_info_df=class_info,
            blended_class_map={},
            blended_class_metadata={},
            blended_teacher_map={},
        )
        return ctx

    no_flag = pd.DataFrame({"teacher id": ["T1"], "school number": ["1"]})  # no primary-teacher column
    missing_file = {"Classes": {"source_files": {"class_info": "ClassInfo.txt"}}}
    with caplog.at_level(logging.WARNING):
        for ctx in (_context(no_flag, {}, {}), _context(pd.DataFrame(), {}, missing_file)):
            EnrollmentTransformer()._classinfo_coteacher_enrollments(
                "teacher id", "Teacher ID", {}, ctx.class_artifacts, ctx, regular_subject_classes={}
            )
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[Enrollments] ")]
    assert len(lines) == 2, lines
    assert all(line.startswith(f"[Enrollments] {COTEACHERS_LEFT_OUT_LOG_ANCHOR} —") for line in lines)


def test_the_not_built_anchor_is_what_the_bulkhead_really_logs(caplog, monkeypatch) -> None:
    """The anchor is derived from a constant — this is the twin that proves the bulkhead logs
    THROUGH it, so the troubleshooting page's search term finds a real line (plan 0053 S4)."""
    import logging

    import pandas as pd

    from src.etl.outcomes import OutcomeLedger
    from src.etl.transformer import DataTransformer

    def _family_raises(self, df, mapping, entity, raw_data, global_config):  # noqa: ANN001, ANN202
        if entity == "Family":
            raise RuntimeError("planted")
        return pd.DataFrame({"Out": [entity]})

    monkeypatch.setattr(DataTransformer, "transform", _family_raises)
    mappings = {
        name: {"source_files": {"p": f"{name}.txt"}, "field_map": {"Out": "c"}} for name in ("Students", "Family")
    }
    raw = {f"{name}.txt": pd.DataFrame({"c": ["x"]}) for name in mappings}
    gc = {"academic_start_month_day": "09-01", "academic_end_month_day": "06-30"}
    with caplog.at_level(logging.ERROR, logger="src.etl.pipeline"):
        pipeline.run_transform(raw, mappings, gc, ledger=OutcomeLedger(["Students", "Family"]))
    assert any(r.getMessage().startswith(f"{_NOT_BUILT_ANCHOR} [Family]") for r in caplog.records)


def test_the_scope_words_are_read_from_the_constant_not_retyped() -> None:
    """The anti-drift property for the two ``--diagnose`` scope words.

    Pinning them against themselves would be vacuous — the real risk is that the report keeps
    saying one thing while the constant this file imports says another, which happens the moment
    someone hand-types the word back into ``_profile_lines``. So the pin is that each literal
    appears EXACTLY ONCE in the module's source: at its own definition. A second occurrence means
    a copy exists that this test does not govern.
    """
    source = (_REPO_ROOT / "src" / "utils" / "diagnostics.py").read_text(encoding="utf-8")
    for word in (SCOPE_SHARED, SCOPE_PER_USER):
        assert source.count(f'"{word}"') == 1, (
            f"{word!r} is spelled more than once in diagnostics.py — the report and this pin can now disagree"
        )


def test_the_machine_scope_lead_really_leads_both_forms() -> None:
    """The doc quotes a PREFIX, so the prefix has to be one the app always renders. Both
    sentences are built from the constant, and this is the twin that proves the build survived
    an edit — a lead that stopped being a prefix would leave the guide describing a line no
    install shows."""
    from src.ui_flet.home_status import MACHINE_SCOPE_LINE_PLAIN, MACHINE_SCOPE_LINE_WITH_PROVENANCE

    assert MACHINE_SCOPE_LINE_WITH_PROVENANCE.startswith(MACHINE_SCOPE_LINE_LEAD)
    assert MACHINE_SCOPE_LINE_PLAIN.startswith(MACHINE_SCOPE_LINE_LEAD)


@pytest.mark.parametrize("name", sorted(_PINNED))
def test_every_pinned_quote_is_still_what_the_app_says(name: str) -> None:
    """The half that stops this file becoming a second copy of the copy: each quote must
    appear in the classifier output that produces it."""
    quote, producer = _PINNED[name]
    if producer is None:
        return  # a module constant / derived value — covered by the derived-rows test above
    assert quote in producer, f"{name} is no longer part of what the app says — it reads {producer!r}"


@pytest.mark.parametrize("relative", sorted(_DOC_QUOTES))
def test_every_declared_quote_is_verbatim(relative: str) -> None:
    """Reword a classifier branch without changing the docs and this goes red."""
    text = _doc_text(relative)
    for name in sorted(_DOC_QUOTES[relative]):
        quote = _PINNED[name][0]
        assert quote in text, f"{relative} no longer quotes {name} verbatim — it should read {quote!r}"


@pytest.mark.parametrize("relative", sorted(_DOC_QUOTES))
def test_an_undeclared_quote_is_absent(relative: str) -> None:
    """The other direction: a doc may not quote copy it has not registered here."""
    text = _doc_text(relative)
    for name in sorted(set(_PINNED) - _DOC_QUOTES[relative]):
        quote = _PINNED[name][0]
        assert quote not in text, f"{relative} quotes {name} but does not declare it — add it to _DOC_QUOTES"


def test_the_it_prerequisites_are_the_apps_own_list() -> None:
    """The hand-to-IT page's three prerequisites must be the app's own, verbatim (plan 0049 S-4).

    They cannot ride ``_PINNED``: that table is declared present in ``_TROUBLESHOOTING``, and
    one of the three contains a phrase ``_RETIRED_PHRASES`` correctly bans from the failure
    page. So the list is proved against its own doc instead — and against the SOURCE constant,
    never a second copy, because an admin holding this page has to be reading the same three
    things the Settings disclosure shows and the failure message lists.
    """
    assert len(GMSA_PREREQUISITES) == 3, "the prerequisite list changed shape — the doc needs re-reading"
    text = _doc_text(_GMSA)
    for item in GMSA_PREREQUISITES:
        assert item in text, f"{_GMSA} no longer states the prerequisite verbatim — it should read {item!r}"


def test_the_unshareable_consequence_survives_in_both_docs() -> None:
    """Replaces the "not yet tested" hedge, retired 2026-09-21 on the owner's decision.

    What that row was really protecting is the one thing a district cannot discover by trying:
    provisioning runs BEFORE registration, so the move to shared settings is already committed
    when a gMSA register then fails, and this version has no way back. A reword that drops the
    hedge is now fine; a reword that drops THAT is a district left with a changed computer and
    no warning it was possible.
    """
    for relative in (_GMSA, _TROUBLESHOOTING):
        assert "cannot move them back" in _doc_text(relative) or "cannot move back" in _doc_text(relative), (
            f"{relative} no longer warns that the move to shared settings is one-way"
        )
    assert "this version cannot undo" in _doc_text("CHANGELOG.md"), (
        "the release notes no longer warn that the move to shared settings is one-way"
    )


@pytest.mark.parametrize("phrase", _RETIRED_PHRASES)
def test_the_retired_coaching_is_gone_from_the_partner_page(phrase: str) -> None:
    """AC A2.7. The app stopped saying these; the page a district reads must have too."""
    assert phrase not in _doc_text(_TROUBLESHOOTING), (
        f"docs/partner/troubleshooting.md still coaches {phrase!r} — retired at plan 0041 S1b / 0046 A7"
    )
