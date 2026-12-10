"""Output schema contract tests — the mechanical enforcement of the published
output contract (``docs/developer/output-contract.md``).

Verifies that the pipeline output for **every** bundled config produces exactly
the entity CSVs that config's run is expected to emit, each with exactly the
contract's columns **in exactly the contract's order**, encoded per the
per-entity BOM rule. A failure here is a partner-visible change that MAY be
rejected by the importer or silently mis-read.

The contract's *data* — :data:`OUTPUT_SCHEMA`, :data:`EXPECTED_ENTITIES`,
:data:`NO_BOM_ENTITIES` — lives in the neutral ``tests/contract_schema.py`` so
the unit and e2e modules can share it without importing this one (which pulls in
the conftest-registered ``ci_flet_pack_smoke`` and an 11-config pipeline sweep).
``tests/test_output_contract_doc.py`` gates that data against the published doc.

Three things are pinned here, and each is a *partner-visible* contract:

1. **Column ORDER equality** (not membership) — ``list(df.columns) == expected``
   per emitted entity. Emitted columns are treated as POSITIONAL:
   order-sensitivity is CONFIRMED for ``StudentAttendance`` (see
   ``src/etl/transformers/student_attendance.py`` — "exact case-sensitive order")
   and is NOT yet confirmed with the partner for the rostering / course feeds, so
   we pin the emitted order and require importer re-confirmation before changing
   it. The published doc is the authority for both the column set and its order;
   ``OUTPUT_SCHEMA`` is its in-test mirror.
2. **The expected-entity table** (:data:`EXPECTED_ENTITIES`) — the single source
   for "which CSVs should this config's contract run have produced". It is NOT
   derivable from config alone: it is ``active_entities ∩ entities whose sources
   this fixture supplies``. Since 2026-09-30 every fixture supplies every file its
   config lists (a missing or row-less required file stops the night — owner
   decisions 2026-09-28), so the two sets coincide; ``sd51myedbc``'s is its 4
   rostering entities plus StudentAttendance (Family is off in the config,
   2026-09-25). Its VALUES are guarded against
   erosion in both directions by
   ``test_expected_entities_track_active_entities`` + :data:`DELIBERATELY_UNCOVERED`.
3. **The on-disk encoding** — the rostering/course CSVs carry the Excel BOM;
   ``StudentAttendance`` must not (``DataLoader.csv_encoding`` is the code SSOT;
   :data:`NO_BOM_ENTITIES` is the contract's own statement of the same rule, and
   a policy test pins the two together).

Parametrized over ALL 12 bundled configs:

* the 7 SpacesEDU rostering configs — myedbc (base), sd40myedbc (CSV files +
  headerless schedule + ATT--* exclusions), sd48myedbc, sd51myedbc (plain
  inheritance + generated emails; Family off), sd54myedbc (renamed source files,
  withdraw-date-only active detection, surname.firstname emails), sd60myedbc
  (Family row_filters, cross-enrollment collapse, sanitized learn60 emails with
  derived admission-year, Home-school rostering), sd74myedbc;
* sd51attendance — StudentAttendance ONLY, from the two HEADERLESS absence GDEs;
* sd83myedbc — standard MyEd BC file naming (same shape as myedbc/mbp_all), all
  7 entities enabled; builds on ``_create_mbp_all_inputs`` and overrides only the
  STAFF file (``_create_sd83_inputs``), whose real header carries the Prefix-stated
  role column its config filters on. Its other overrides —
  extended homeroom grades, a lower course-grade floor, blanked Date of Birth —
  remain business-logic differences the shared fixture exercises as-is;
* the 3 myBlueprint+ tiers — mbp_all (all 7), mbp_core (Students + the two course
  CSVs), mbponly (the two course CSVs only, reusing the committed
  ``tests/snapshots/mbp_input/`` fixtures its own e2e test owns).

Fixture provenance differs by builder, and the difference matters:

* the **seven district builders** mirror that district's REAL GDE header shape —
  column names verified against the district extracts — with fully synthetic
  rows, so the per-district mapping quirks are exercised end-to-end;
* the **two sd51attendance builders** are authored from the YAML ``headers:``
  blocks in ``myedbc_mapping.yaml`` (the injected file-order column lists), NOT
  from a district extract;
* the **two course-GDE builders** are a READ-SUBSET authored from the
  StudentCourses field_map / ``source_columns`` roles — an 8-column subset whose
  order deliberately differs from the 17/16-column committed
  ``tests/snapshots/mbp_input/`` fixtures (source column ORDER is irrelevant: the
  extractor normalizes to a name-keyed frame);
* ``mbponly`` reuses those committed fixtures unchanged.

``TestDistrictQuirks`` pins the quirk behaviours per district via indirect
parametrization (reusing the module-scoped pipeline run for that district).
"""

import shutil
from pathlib import Path

import ci_flet_pack_smoke as smoke  # loaded + registered by tests/conftest.py
import pandas as pd
import pytest

from src.etl import output_layout
from src.etl.loader import DataLoader
from src.etl.required_fields import REQUIRED_OUTPUT_FIELDS
from src.etl.transformers.ids import is_blank_series
from src.main import main

# The contract's DATA lives in the neutral shared module (see its docstring for
# why the dependency runs this way and not the reverse). Re-bound here as
# module-level names so `test_contract.OUTPUT_SCHEMA` / `.EXPECTED_ENTITIES`
# stay the documented handles — the same objects, one definition.
from tests.contract_schema import (
    EXPECTED_ENTITIES,
    NO_BOM_ENTITIES,
    ORDER_AUTHORITY,
    OUTPUT_SCHEMA,
)
from tests.test_pipeline_e2e_mbponly import FIXTURE_DIR as MBP_GDE_DIR


def _entity_csvs(output_dir: Path) -> list[Path]:
    """Every entity CSV a run wrote (DSYNC-57 layout: the standalone feeds at the top level,
    the rostering CSVs in ``csv/``)."""
    return sorted([*output_dir.glob("*.csv"), *(output_dir / output_layout.ROSTERING_SUBDIR).glob("*.csv")])


UTF8_BOM = b"\xef\xbb\xbf"

#: The ONLY entities a config actively enables that this module's fixtures
#: deliberately do NOT supply sources for — i.e. the only sanctioned gap between
#: ``active_entities()`` and :data:`EXPECTED_ENTITIES`, across every bundled
#: config. EMPTY since 2026-09-30: sd51myedbc's absence GDEs used to be withheld to
#: pin "a missing attendance drop never blocks rostering", which the owner reversed
#: on 2026-09-28 (a MISSING listed file now stops the night), so its fixture ships
#: them and no config has a gap.
#:
#: Every gap must be declared HERE, not silently absorbed into a frozenset:
#: shrinking an ``EXPECTED_ENTITIES`` value to make a red test green now fails
#: ``test_expected_entities_track_active_entities``, and a future config that
#: enables an entity whose sources no fixture supplies fails it too.
DELIBERATELY_UNCOVERED: dict[str, frozenset[str]] = {}

VALID_STAFF_ROLES = {"teacher", "administrator"}
VALID_ENROLLMENT_ROLES = {"student", "teacher"}

# ---------------------------------------------------------------------------
# GDE data builders (shared across all district fixtures)
# ---------------------------------------------------------------------------


def _write_student_demographic(path: Path, filename: str) -> None:
    pd.DataFrame(
        {
            "Student Number": ["S001", "S002", "S003"],
            "Legal First Name": ["Alice", "Bob", "Charlie"],
            "Legal Surname": ["Smith", "Jones", "Brown"],
            "Date of birth": ["2010-01-15", "2009-06-20", "2011-03-10"],
            "Grade": ["3", "10", "12"],
            "School Number": ["100", "200", "200"],
            "Homeroom": ["A1", "C3", "C4"],
            "Previous school number": ["", "", ""],
            "Usual First Name": ["", "", ""],
            "Usual surname": ["", "", ""],
            "Student email address": ["alice@test.ca", "bob@test.ca", "charlie@test.ca"],
            "Enrolment Status": ["Active", "Active", "Active"],
            "Teacher Name": ["Ms. Harper", "Mrs. Liu", "Mr. Singh"],
            "Teacher ID": ["T001", "T003", "T004"],
        }
    ).to_csv(path / filename, index=False)


#: The Teacher ID present in every staff fixture but marked "Inactive" — a
#: departed employee who teaches nothing. Every emitted Staff.csv must exclude
#: them; keeping them in the fixture (rather than a district-specific one) means
#: no config can regress the exclusion silently. Deliberately NOT one of the
#: teaching T001/T003/T004, so the schedule/class joins are untouched.
#: Currently employed, does not teach, holds no section — must NEVER be published
#: as an administrator, and must not be published at all (plan 0052).
_SUPPORT_STAFF_ID = "T910"

_DEPARTED_TEACHER_ID = "T009"

#: The contact EVERY Family ``row_filters`` fixture marks as a NON-guardian, and
#: the guardian alongside them. Both carry a populated email on purpose: the
#: filter is the only thing that separates them, so a config that lost it would
#: still emit a fully-populated row and pass every other assertion in this
#: module. Twinned in ``test_family_excludes_non_guardian_contacts`` /
#: ``…_keeps_guardian_contacts`` — an exclusion that emptied Family.csv must not
#: pass either.
_NON_GUARDIAN_CONTACT_EMAIL = "nonguardian@mail.com"
_GUARDIAN_CONTACT_EMAIL = "john@mail.com"


def _write_staff(path: Path, filename: str) -> None:
    """The shared staff GDE shape — including the real export's "Staff Status".

    Every real district drop seen so far (SD40, SD60, SD74, Unity Christian)
    carries this UNFILTERED column, so the fixture does too: the departed row is
    the positive twin for the "Staff.csv excludes departed staff" assertion.

    ``_SUPPORT_STAFF_ID`` is CURRENTLY EMPLOYED but does not teach and appears in
    no timetable — an education assistant or school secretary. Until 2026-09-22
    they were published as an ``administrator`` at every district using the
    default mapping, and this fixture could not have caught it: every row was
    ``"Y"``, so the branch was never exercised (the SD74 snapshot golden has the
    same blind spot, which is why that regression test does not move either).
    """
    pd.DataFrame(
        {
            "Teacher ID": ["T001", "T003", "T004", _DEPARTED_TEACHER_ID, _SUPPORT_STAFF_ID],
            "First Name": ["Jane", "Linda", "Raj", "Dana", "Sam"],
            "Last Name": ["Harper", "Liu", "Singh", "Okafor", "Ellis"],
            "Email Address": [
                "harper@school.ca",
                "liu@school.ca",
                "singh@school.ca",
                "okafor@school.ca",
                "ellis@school.ca",
            ],
            "Teaching Staff": ["Y", "Y", "Y", "Y", "N"],
            "School Number": ["100", "200", "200", "100", "100"],
            "Staff Status": ["Active", "Active", "Active", "Inactive", "Active"],
        }
    ).to_csv(path / filename, index=False)


def _write_sd83_staff(path: Path, filename: str = "StaffInformationEnhanced.txt") -> None:
    """SD83's REAL staff header shape, which the shared :func:`_write_staff` lacks.

    Their export adds `Prefix` — MyEd BC's courtesy-title column, repurposed to
    state the ROLE. Two rows exist ONLY to be excluded, by two DIFFERENT
    mechanisms, so the district's fixture proves each does something:

    * `T900` is a real, currently-employed person whose Prefix holds a courtesy
      title rather than a role — excluded by SD83's own `row_filters`;
    * :data:`_DEPARTED_TEACHER_ID` is a former teacher whose Prefix is a perfectly
      valid role — excluded by `filter_departed_staff`, which SD83's config says
      nothing about. Reusing that shared id (rather than a district-local one)
      is what keeps SD83 inside `test_staff_excludes_departed_staff`'s sweep
      instead of passing it vacuously.

    T001/T003/T004 keep the same ids, names and schools as the shared fixture, so
    every cross-entity assertion (enrollments referencing staff, class teacher
    prefixes) lines up with the other districts.
    """
    pd.DataFrame(
        {
            "School Number": ["100", "200", "200", "100", "200"],
            "User Name": ["jharper", "lliu", "rsingh", "mgrant", "dpast"],
            "Teaching Staff": ["Y", "Y", "Y", "Y", "Y"],
            "Teacher ID": ["T001", "T003", "T004", "T900", _DEPARTED_TEACHER_ID],
            "Name": ["Harper, Jane", "Liu, Linda", "Singh, Raj", "Grant, Mia", "Past, Dana"],
            # T004's Prefix says Administrator while its Teaching Staff flag says
            # "Y" — the one row where the two disagree, so a config that silently
            # kept reading the flag cannot pass `test_sd83_staff_roles_come_from_prefix`.
            "Prefix": ["Teacher", "Teacher", "Administrator", "Mr.", "Teacher"],
            "Last Name": ["Harper", "Liu", "Singh", "Grant", "Past"],
            "First Name": ["Jane", "Linda", "Raj", "Mia", "Dana"],
            "Email Address": [
                "harper@school.ca",
                "liu@school.ca",
                "singh@school.ca",
                "grant@school.ca",
                "past@school.ca",
            ],
            "Staff Status": ["Active", "Active", "Active", "Active", "Inactive"],
        }
    ).to_csv(path / filename, index=False)


#: The one synthetic course catalog every fixture shares. The rostering districts
#: only need (School Number, Course Code, Title) for the Classes title join; the
#: myBlueprint+ tiers additionally read Grade Level + Credit Value (the two
#: columns CourseInfo's field_map sources), so the same rows carry them and the
#: two shapes can never drift apart.
_COURSE_CATALOG: list[dict[str, str]] = [
    {"School Number": "100", "Course Code": "HR-3", "Title": "Homeroom 3", "Grade Level": "03", "Credit Value": "0"},
    {"School Number": "200", "Course Code": "MAT10", "Title": "Math 10", "Grade Level": "10", "Credit Value": "4"},
    {"School Number": "200", "Course Code": "ENG12", "Title": "English 12", "Grade Level": "12", "Credit Value": "4"},
]
_ROSTERING_COURSE_COLUMNS = ["School Number", "Course Code", "Title"]


def _write_course_info(path: Path, filename: str = "CourseInformation.txt", *, catalog: bool = False) -> None:
    """Write CourseInformation.txt.

    ``catalog=True`` adds the two columns the CourseInfo entity's field_map
    sources (Grade Level -> "Grade", Credit Value -> "Credit Value"); only the
    myBlueprint+ tiers enable that entity, so the rostering fixtures stay on the
    3-column rostering shape.
    """
    df = pd.DataFrame(_COURSE_CATALOG)
    if not catalog:
        df = df[_ROSTERING_COURSE_COLUMNS]
    df.to_csv(path / filename, index=False)


def _write_base_schedule(path: Path, filename: str, section_col: str = "Section Letter") -> None:
    """The canonical MyEd BC schedule shape shared by the base-like districts."""
    pd.DataFrame(
        {
            "Student Number": ["S001", "S002", "S003"],
            "Student ID": ["S001", "S002", "S003"],
            "School Number": ["100", "200", "200"],
            "School Year": ["2025/2026", "2025/2026", "2025/2026"],
            "Grade": ["3", "10", "12"],
            "Master Timetable ID": ["MT001", "MT002", "MT003"],
            "Teacher ID": ["T001", "T003", "T004"],
            section_col: ["A", "A", "A"],
            "District Course Code": ["HR-3", "MAT10", "ENG12"],
            "Primary Teacher": ["Y", "Y", "Y"],
            "Teacher Name": ["Harper", "Liu", "Singh"],
        }
    ).to_csv(path / filename, index=False)


def _write_family(path: Path, filename: str, last_name_col: str = "Last Name") -> None:
    # Contacts for BOTH population halves: S001 (grade 3) and S002 (grade 10) —
    # the 8-12-scoped sd27myedbc roster-filters S001's contact away, so the
    # S002 row is what keeps its Family.csv non-empty in the sweep.
    pd.DataFrame(
        {
            "Student Number": ["S001", "S002"],
            "First Name": ["John", "Mei"],
            last_name_col: ["Smith", "Wong"],
            "Email Address": ["john@mail.com", "mei@mail.com"],
        }
    ).to_csv(path / filename, index=False)


#: One ClassInformation row per section of :func:`_write_base_schedule`:
#: (School Number, Teacher ID, Master Timetable ID, Course Code).
_BASE_SECTIONS: tuple[tuple[str, str, str, str], ...] = (
    ("100", "T001", "MT001", "HR-3"),
    ("200", "T003", "MT002", "MAT10"),
    ("200", "T004", "MT003", "ENG12"),
)


def _write_class_info(
    path: Path, filename: str, sections: tuple[tuple[str, str, str, str], ...] = _BASE_SECTIONS
) -> None:
    """A COMPLETE ClassInformation export: one row per schedule section (owner ruling 2026-09-30).

    The input gate stops a night whose ClassInformation is present with no data rows
    (owner decision 2026-09-28), so every fixture now ships the rows a real export
    carries, consistent with its schedule: the section's school, primary teacher (flag
    ``Y``), Master Timetable ID, course code, section letter, and the four time-slot
    columns the base mapping's blended detection keys on. Each section has its OWN
    period, so no two share a teacher + time slot and no blend forms; the section letter
    is ``A`` (as in the schedule) and names no homeroom, so the co-teacher path links no
    row the schedule has not already produced. The outputs are therefore exactly what
    the schedule alone decides — but blended detection and the co-teacher path now RUN
    on every fixture (§5 #39 and #15 reachable end to end), where the header-only file
    they replace short-circuited both.
    """
    pd.DataFrame(
        {
            "School Number": [school for school, _t, _m, _c in sections],
            "Course Code": [code for _s, _t, _m, code in sections],
            "Teacher ID": [teacher for _s, teacher, _m, _c in sections],
            "Primary Teacher": ["Y"] * len(sections),
            "Section Letter": ["A"] * len(sections),
            "Semester": ["S1"] * len(sections),
            "Term": ["T1"] * len(sections),
            "Day": ["1"] * len(sections),
            "Period": [str(slot) for slot in range(1, len(sections) + 1)],
            "Master Timetable ID": [mtid for _s, _t, mtid, _c in sections],
        }
    ).to_csv(path / filename, index=False)


# ---------------------------------------------------------------------------
# myBlueprint+ course GDEs (CourseInfo + StudentCourses)
#
# Shaped like tests/snapshots/mbp_input/ (the committed mbponly fixtures) but
# keyed to THIS module's synthetic population (S001-S003 at schools 100/200), so
# the roster and the transcripts describe one coherent district. That matters:
# StudentCourses applies the zero-orphan filter against `Students.csv`, so
# borrowing the mbponly fixtures' 4000001/4000002 students would filter the frame
# to empty and mbp_all/mbp_core would emit no StudentCourses.csv at all.
# ---------------------------------------------------------------------------


def _write_course_history(path: Path, filename: str = "StudentCourseHistory.txt") -> None:
    """Two completed history rows: one pass (75) and one fail (45).

    ``Full Course Code`` ends with ``-<Section>`` so the section-stripping layer
    is exercised end-to-end; the fail row leaves the retake door open for the
    matching selection row below. This module asserts only that the entity is
    emitted with the contract's columns (row-level behaviour pinned in
    tests/test_transform_student_courses.py).
    """
    pd.DataFrame(
        {
            "School Number": ["200", "200"],
            "Student Number": ["S002", "S003"],
            "Course Code": ["MAT10", "ENG12"],
            "Full Course Code": ["MAT10-S1 - A", "ENG12-S1 - A"],
            "Section": ["S1 - A", "S1 - A"],
            "Final Mark": ["75", "45"],
            "DL Start Date": ["05-Sep-2024", "05-Sep-2024"],
            "DL Completion Date": ["30-Jan-2025", "30-Jan-2025"],
        }
    ).to_csv(path / filename, index=False)


def _write_course_selection(path: Path, filename: str = "StudentCourseSelection.txt") -> None:
    """Two selection rows exercising BOTH selection-pass branches.

    S002/MAT10 was already passed -> excluded. S003/ENG12 was failed and this
    selection starts LATER than the history row -> a retake, included. This
    module asserts only that the entity is emitted with the contract's columns
    (row-level behaviour pinned in tests/test_transform_student_courses.py).
    """
    pd.DataFrame(
        {
            "School Year": ["2025/2026", "2025/2026"],
            "School Number": ["200", "200"],
            "Student Number": ["S002", "S003"],
            "Course Code": ["MAT10", "ENG12"],
            "Section": ["S1", "S1"],
            "Master Timetable ID": ["MT002", "MT003"],
            "Teacher ID": ["T003", "T004"],
            "DL Start Date": ["05-Sep-2025", "05-Sep-2025"],
        }
    ).to_csv(path / filename, index=False)


# ---------------------------------------------------------------------------
# StudentAttendance GDEs — BOTH files are HEADERLESS
#
# Column names are injected at extract time from the `headers:` blocks in
# myedbc_mapping.yaml, so these fixtures prove that injection end-to-end (the
# same shape the SD40 headerless schedule fixture uses: dict keys document the
# file-order positions, `header=False` omits them on disk). The full MyEd
# Data-Elements column lists are written even though only a handful are read —
# a short row would silently shift every injected name.
# ---------------------------------------------------------------------------


def _write_daily_absences(path: Path, filename: str = "StudentDailyAbsences.txt") -> None:
    """K-7 Student Daily Absences (18 columns) — DERIVED category + row multiplicity.

    S001: (A, N) at a full-day portion -> category "A", TWO half-day rows.
    S002: (T, Y) at a half-day portion -> category "L-E", ONE row. This module
    asserts only that the entity is emitted with the contract's columns and
    encoding (row-level behaviour pinned in
    tests/test_transform_student_attendance.py).
    """
    pd.DataFrame(
        {
            "School Number": ["100", "100"],
            "Student Number": ["S001", "S002"],
            "Student Legal Last Name": ["Smith", "Jones"],
            "Student Legal First Name": ["Alice", "Bob"],
            "Grade": ["03", "05"],
            "Homeroom": ["A1", "A2"],
            "Teacher Name": ["Harper", "Harper"],
            "Absence Date": ["18-Sep-2024", "19-Sep-2024"],
            "Reason Code AM": ["", ""],
            "Sub Allocation Code AM": ["", ""],
            "Authorized AM": ["N", "Y"],
            "Reason Code PM": ["", ""],
            "Sub Allocation Code PM": ["", ""],
            "Authorized PM": ["", ""],
            "Absent Code AM": ["A", "T"],
            "Absent Code PM": ["", ""],
            "Teacher ID": ["T001", "T001"],
            "Portion Absent": [1.0, 0.5],
        }
    ).to_csv(path / filename, index=False, header=False)


def _write_period_absences(path: Path, filename: str = "StudentPeriodAbsencesEnhanced.txt") -> None:
    """8-12 Student Period Absences — PER-PERIOD PASS-THROUGH.

    SD51's **Enhanced** export: 19 columns and HEADERFUL, so it is written with its
    own header row and gets no injected headers (DECISIONS 2026-09-12 — the base's
    ``headers:`` block is keyed on the standard ``StudentPeriodAbsences.txt``, which
    this district does not send). One output row per input row, category passed
    through as-is (including the non-accepted "OffSite", which SpacesEDU ignores
    rather than rejects).
    """
    pd.DataFrame(
        {
            "School Number": ["200", "200"],
            "Student Number": ["S003", "S003"],
            "Student Legal Last Name": ["Brown", "Brown"],
            "Student Legal First Name": ["Charlie", "Charlie"],
            "Grade": ["12", "12"],
            "Homeroom": ["C4", "C4"],
            "Teacher Name": ["Singh", "Singh"],
            "Absence Date": ["2024-09-20", "20-Sep-2024"],
            "Course Code": ["ENG12", "ENG12"],
            "Absence Category": ["A", "OffSite"],
            "Absence Sub Allocation Code": ["", ""],
            "Authorized Absence Code": ["", ""],
            "Office Reason": ["", ""],
            "Section Letter": ["A", "A"],
            "Period Id": ["1", "2"],
            "Teacher ID": ["T004", "T004"],
            "School Course Code": ["ENG12", "ENG12"],
            "Flavour": ["", ""],
            "Schedule Term": ["S1", "S1"],
        }
    ).to_csv(path / filename, index=False, header=True)


# ---------------------------------------------------------------------------
# Per-district input file creation
# ---------------------------------------------------------------------------


def _create_myedbc_inputs(d: Path, *, course_catalog: bool = False) -> None:
    """The standard MyEd BC file set. ``course_catalog`` widens CourseInformation.txt
    to its catalog shape for the myBlueprint+ tiers (see :func:`_write_course_info`)."""
    _write_student_demographic(d, "StudentDemographicInformation.txt")
    _write_staff(d, "StaffInformationEnhanced.txt")
    _write_base_schedule(d, "StudentSchedule.txt")
    _write_course_info(d, catalog=course_catalog)
    _write_family(d, "EmergencyContactInformation.txt")
    _write_class_info(d, "ClassInformationEnh.txt")


def _create_sd48_inputs(d: Path) -> None:
    _write_student_demographic(d, "StudentDemographicEnhanced.txt")
    _write_staff(d, "StaffInformation.txt")
    _write_base_schedule(d, "StudentSchedule.txt")
    _write_course_info(d)
    _write_family(d, "EmergencyContactInformation.txt")
    _write_class_info(d, "ClassInformationEnh.txt")


def _create_sd45_inputs(d: Path) -> None:
    """sd45myedbc: the district's own `.csv` extract names. The schedule is the standard
    Student Schedule GDE (`StudentSchedule.csv`, the base's shape), never the Drops extract
    (tests/test_sd45_real_schedule_headers.py). Also writes the ClassInformationEnhanced.csv the
    district has sent since 2026-10-13. It feeds co-teachers only: the config keeps blended
    detection off, so the file stays optional."""
    _write_student_demographic(d, "StudentDemographicEnhanced.csv")
    _write_staff(d, "StaffInformationEnhanced.csv")
    _write_base_schedule(d, "StudentSchedule.csv")
    _write_course_info(d, "CourseInformationEnhanced.csv")
    _write_family(d, "EmergencyContactInfoEnhanced.csv")
    _write_class_info(d, "ClassInformationEnhanced.csv")


def _create_sd74_inputs(d: Path) -> None:
    _write_student_demographic(d, "StudentDemographicInformation.txt")
    # SD74 ships the USUAL name in both name pairs, and its export populates every usual
    # name (MyEd defaults usual to legal; 1566/1566 on the 2026-12-10 drop), so the fixture
    # carries usual names too rather than the shared blanks.
    demo = pd.read_csv(d / "StudentDemographicInformation.txt", dtype=str, keep_default_na=False)
    demo["Usual First Name"] = demo["Legal First Name"]
    demo["Usual surname"] = demo["Legal Surname"]
    demo.to_csv(d / "StudentDemographicInformation.txt", index=False)
    _write_staff(d, "StaffInformation.txt")
    _write_base_schedule(d, "studentcourseselection.txt", section_col="Section")
    _write_course_info(d)
    _write_family(d, "ParentInformation.txt", last_name_col="Surname")
    _write_class_info(d, "ClassInfoEnhanced.txt")


def _create_sd40_inputs(d: Path) -> None:
    """SD40 (New Westminster): CSV extracts, HEADERLESS schedule, ATT--* exclusions.

    The schedule CSV is written WITHOUT a header row — column names are injected
    at extract time from the ``headers:`` block in sd40myedbc_mapping.yaml, so
    this fixture proves that injection end-to-end. An ATT--AM bookkeeping row
    (MT900) exercises ``excluded_course_codes``.
    """
    # Real SD-40_StudentDemographic.csv header subset (two-L "Enrollment status").
    pd.DataFrame(
        {
            "School number": ["100", "200", "200"],
            "Student number": ["S001", "S002", "S003"],
            "Homeroom": ["A1", "C3", "C4"],
            "Teacher name": ["Ms. Harper", "Mrs. Liu", "Mr. Singh"],
            "Legal surname": ["Smith", "Jones", "Brown"],
            "Legal first name": ["Alice", "Bob", "Charlie"],
            "Usual surname": ["", "", ""],
            "Usual first name": ["", "", ""],
            "Date of birth": ["2010-01-15", "2009-06-20", "2011-03-10"],
            "Grade": ["3", "10", "12"],
            "Enrollment status": ["Active", "Active", "Active"],
            "Next school code": ["", "", ""],
            "Student email address": ["", "", ""],
            "Teacher ID": ["T001", "T003", "T004"],
        }
    ).to_csv(d / "SD-40_StudentDemographic.csv", index=False)
    _write_staff(d, "SD-40_StaffInformation.csv")
    # HEADERLESS schedule — the 20 columns of the YAML `headers` block, in file
    # order (dict keys document the positions; header=False omits them on disk).
    pd.DataFrame(
        {
            "School Year": ["2025/2026"] * 4,
            "School Number": ["100", "200", "200", "200"],
            "Student Number": ["S001", "S002", "S003", "S002"],
            "PEN": ["P001", "P002", "P003", "P002"],
            "Grade": ["3", "10", "12", "10"],
            "Homeroom": ["A1", "C3", "C4", "C3"],
            "Course School Number": ["100", "200", "200", "200"],
            "Course Code": ["HR-3", "MAT10", "ENG12", "ATT--AM"],
            "District Course Code": ["HR-3", "MAT10", "ENG12", "ATT--AM"],
            "Course Title": ["Homeroom 3", "Math 10", "English 12", "AM Attendance"],
            "Short Name": ["HR3", "MA10", "EN12", "ATTAM"],
            "Period": ["1", "2", "3", "4"],
            "Day": ["1", "1", "1", "1"],
            "Semester": ["S1", "S1", "S1", "S1"],
            "Section Letter": ["A", "A", "A", "A"],
            "Master Timetable ID": ["MT001", "MT002", "MT003", "MT900"],
            "Teacher ID": ["T001", "T003", "T004", "T003"],
            "Teacher Name": ["Harper", "Liu", "Singh", "Liu"],
            "Primary Teacher": ["Y", "Y", "Y", "Y"],
            "Enrolment Status": ["Active", "Active", "Active", "Active"],
        }
    ).to_csv(d / "SD-40_StudentSchedule.csv", index=False, header=False)
    _write_course_info(d, "SD-40_CourseInformation.csv")
    _write_family(d, "SD-40_StudentEmergencyContact.csv")
    # Real SD-40_ClassInformation.csv has NO Master Timetable ID column, so
    # blended detection must fall back to the deduplicated schedule.
    pd.DataFrame(
        {
            "School Number": ["200"],
            "Course Code": ["MAT10"],
            "Teacher Id": ["T003"],
            "Primary Teacher": ["Y"],
            "Section Letter": ["A"],
            "Semester": ["S1"],
            "Term": ["T1"],
            "Day": ["1"],
            "Period": ["2"],
        }
    ).to_csv(d / "SD-40_ClassInformation.csv", index=False)


def _create_sd51_inputs(d: Path) -> None:
    """SD51 (Boundary): plain base inheritance + generated {student number} emails.

    SD51's drop carries BOTH absence GDEs (the headerless daily file and the headerful
    Enhanced period file — the shapes ``_create_sd51attendance_inputs`` writes), so the
    enabled StudentAttendance entity builds beside the 4 rostering CSVs SD51 enables.
    Until 2026-09-30 they were withheld to pin "a missing attendance drop never blocks
    rostering"; the owner reversed that on 2026-09-28 (a MISSING listed file stops the
    night — only a PRESENT absence file may be row-less), so the fixture now ships the
    complete export (owner ruling 2026-09-30). The contacts file is still written, as the real drop carries one,
    and the bundled config simply does not read it: Family is OFF for SD51
    (2026-09-25 — its real contacts export has no email column). Tests that need
    an SD51-shaped Family run (tests/test_standing_empty_warning.py) enable it
    through their own overlay config.
    """
    _write_student_demographic(d, "StudentDemographicEnhanced.txt")
    _write_staff(d, "StaffInformation.txt")
    _write_base_schedule(d, "StudentSchedule.txt")
    _write_course_info(d)
    _write_family(d, "EmergencyContactInformation.txt")
    _write_class_info(d, "ClassInformationEnh.txt")
    _write_daily_absences(d)
    _write_period_absences(d)


def _create_sd54_inputs(d: Path) -> None:
    """SD54 (Bulkley Valley): renamed lowercase files, no enrollment-status column.

    The real SD54 demographic has NO "Enrollment status" column, so active
    detection falls back to the withdraw date (S004 has a past date → dropped).
    Emails are generated as {legal surname}.{usual first name}@sd54.bc.ca. An
    ATT--AM row (MT900) exercises ``excluded_course_codes`` via the schedule's
    "District Course Code" column (SD54's schedule has no plain "Course Code").
    """
    pd.DataFrame(
        {
            "School number": ["100", "200", "200", "200"],
            "Student number": ["S001", "S002", "S003", "S004"],
            "Homeroom": ["A1", "C3", "C4", "C5"],
            "Teacher name": ["Ms. Harper", "Mrs. Liu", "Mr. Singh", "Mr. Singh"],
            "Legal surname": ["Smith", "Jones", "Brown", "White"],
            "Legal first name": ["Alice", "Bob", "Charlie", "Wendy"],
            "Usual surname": ["", "", "", ""],
            "Usual first name": ["Ali", "Rob", "Chuck", "Wen"],
            "Date of birth": ["2010-01-15", "2009-06-20", "2011-03-10", "2009-11-30"],
            "Grade": ["3", "10", "12", "11"],
            "Withdraw date": ["", "", "", "2024-09-15"],
            "Teacher ID": ["T001", "T003", "T004", "T004"],
        }
    ).to_csv(d / "StudentDemographicInformation.txt", index=False)
    _write_staff(d, "staffinformation.txt")
    # Real studentschedule.txt shape: "Student ID", District Course Code only,
    # "Semester/Term" — plus the ATT--AM bookkeeping row.
    pd.DataFrame(
        {
            "School Year": ["2025/2026"] * 4,
            "School Number": ["100", "200", "200", "200"],
            "Student ID": ["S001", "S002", "S003", "S002"],
            "Grade": ["3", "10", "12", "10"],
            "Homeroom": ["A1", "C3", "C4", "C3"],
            "District Course Code": ["HR-3", "MAT10", "ENG12", "ATT--AM"],
            "Course Title": ["Homeroom 3", "Math 10", "English 12", "AM Attendance"],
            "Period": ["1", "2", "3", "4"],
            "Day": ["1", "1", "1", "1"],
            "Semester/Term": ["S1", "S1", "S1", "S1"],
            "Section Letter": ["A", "A", "A", "A"],
            "Master Timetable ID": ["MT001", "MT002", "MT003", "MT900"],
            "Teacher ID": ["T001", "T003", "T004", "T003"],
            "Teacher Name": ["Harper", "Liu", "Singh", "Liu"],
            "Primary Teacher": ["Y", "Y", "Y", "Y"],
        }
    ).to_csv(d / "studentschedule.txt", index=False)
    _write_course_info(d, "courseinformation.txt")
    # S004's contact must be dropped with the student (active-roster filter).
    pd.DataFrame(
        {
            "Student Number": ["S001", "S004"],
            "First Name": ["John", "Wanda"],
            "Last Name": ["Smith", "White"],
            "Email Address": ["john@mail.com", "wanda@mail.com"],
        }
    ).to_csv(d / "EmergencyContactInformationEnhanced.txt", index=False)
    _write_class_info(d, "classinformationenhanced.txt")


def _create_sd60_inputs(d: Path) -> None:
    """SD60 (Peace River North): the most-overridden district config.

    Exercises: Family ``row_filters`` (Parent Auth / Guardian = Y), generated
    learn60 emails (sanitize + derived admission-year yy), rostering under
    "Home school number", cross-enrollment collapse (S002 Active at schools
    200 AND 300 → one Students row, enrollments preserved at both), the base
    active_values dropping "Active No Primary" (S005), and ATT--AM exclusion.
    """
    pd.DataFrame(
        {
            "School number": ["200", "300", "100", "210", "200"],
            "Student number": ["S002", "S002", "S001", "S003", "S005"],
            "Homeroom": ["C3", "C3", "A1", "C4", "C5"],
            "Teacher name": ["Mrs. Liu", "Mrs. Liu", "Ms. Harper", "Mr. Singh", "Mr. Singh"],
            "Legal surname": ["Jones", "Jones", "Smith", "O'Brien", "Turner"],
            "Legal first name": ["Bob", "Bob", "Alice", "Mary-Jane", "Eve"],
            "Usual surname": ["", "", "", "", ""],
            "Usual first name": ["", "", "", "", ""],
            "Date of birth": ["2009-06-20", "2009-06-20", "2010-01-15", "2011-03-10", "2010-08-01"],
            "Grade": ["10", "10", "3", "12", "11"],
            "Enrollment status": ["Active", "Active", "Active", "Active", "Active No Primary"],
            "Admission date": ["2014-05-01", "2014-05-01", "2015-09-08", "2016-01-15", "2017-09-05"],
            "Home school number": ["200", "200", "100", "200", "200"],
            "Next school code": ["", "", "", "", ""],
            "Student email address": ["", "", "", "", ""],
            "Teacher ID": ["T003", "T003", "T001", "T004", "T004"],
        }
    ).to_csv(d / "Spaces_StudentDemoEnh.txt", index=False)
    _write_staff(d, "Spaces_StaffInfo.txt")
    # Real schedule shape: "Course Code" + "Section" (no
    # Section Letter, no Primary Teacher flag). S002 has classes at BOTH its
    # schools; the ATT--AM row (MT900) must be excluded.
    pd.DataFrame(
        {
            "School Year": ["2025/2026"] * 5,
            "School Number": ["100", "200", "300", "200", "200"],
            "Student Number": ["S001", "S002", "S002", "S003", "S002"],
            "Grade": ["3", "10", "10", "12", "10"],
            "Teacher Name": ["Harper", "Liu", "Singh", "Singh", "Liu"],
            "Semester": ["S1", "S1", "S1", "S1", "S1"],
            "Course Code": ["HR-3", "MAT10", "SCI10", "ENG12", "ATT--AM"],
            "Section": ["A", "A", "A", "A", "A"],
            "Master Timetable ID": ["MT001", "MT002", "MT202", "MT003", "MT900"],
            "Teacher ID": ["T001", "T003", "T004", "T004", "T003"],
        }
    ).to_csv(d / "Spaces_StudentSchedule.txt", index=False)
    pd.DataFrame(
        {
            "School Number": ["100", "200", "300", "200"],
            "Course Code": ["HR-3", "MAT10", "SCI10", "ENG12"],
            "Title": ["Homeroom 3", "Math 10", "Science 10", "English 12"],
        }
    ).to_csv(d / "Spaces_CourseInfo.txt", index=False)
    # row_filters keep only Parent Auth / Guardian = Y (the N contact drops).
    pd.DataFrame(
        {
            "Student Number": ["S001", "S001"],
            "First Name": ["John", "Nana"],
            "Last Name": ["Smith", "Elder"],
            "Email Address": [_GUARDIAN_CONTACT_EMAIL, _NON_GUARDIAN_CONTACT_EMAIL],
            "Parent Auth / Guardian": ["Y", "N"],
        }
    ).to_csv(d / "Spaces_EmergencyContactENH.txt", index=False)
    _write_class_info(
        d,
        "Spaces_ClassInfo.txt",
        (
            ("100", "T001", "MT001", "HR-3"),
            ("200", "T003", "MT002", "MAT10"),
            ("300", "T004", "MT202", "SCI10"),
            ("200", "T004", "MT003", "ENG12"),
        ),
    )
    # SD60 delivers attendance in the SAME drop as rostering, so this config
    # emits StudentAttendance too. Both bands are HEADERFUL here (contrast
    # SD51's headerless GDEs, whose column names come from the base `headers`
    # block). The daily rows exercise the derivations rather than just the
    # plumbing: a full-day absence (portion 1.0) becomes TWO output rows, an
    # authorized absence maps A|Y -> "A-E", and a tardy stays ONE row.
    pd.DataFrame(
        {
            "School Number": ["100", "200", "200"],
            "Student Number": ["S001", "S002", "S003"],
            "Absence Date": ["2025-10-01", "2025-10-01", "2025-10-02"],
            # SD60's daily file holds grades 01-06 (K-7 weighting: 0.5 day per row).
            "Grade": ["01", "04", "06"],
            # SD60 spells this "Absence Code Am"; the base default is
            # "absent code am" — the config overrides the column name.
            "Absence Code Am": ["A", "A", "T"],
            "Authorized Am": ["N", "Y", "N"],
            "Portion Absent": ["1.0000", "0.5000", "1.0000"],
        }
    ).to_csv(d / "Spaces_DailyAbs.txt", index=False)
    # Period band is a per-period PASS-THROUGH: the GDE category ships as-is.
    pd.DataFrame(
        {
            "School Number": ["200", "200"],
            "Student Number": ["S002", "S003"],
            "Absence Date": ["2025-10-03", "2025-10-03"],
            "Absence Category": ["A-E", "L"],
        }
    ).to_csv(d / "Spaces_PeriodAbsEnh.txt", index=False)


def _create_sd38_inputs(d: Path) -> None:
    """SD38 (Richmond): mbp_core shape (Students + the two course feeds) plus
    ``Home School Number`` for ``cross_enrollment`` and ``Student Email`` (NOT
    the base default ``Student email address``) for the Email Address override.

    ``Home School Number`` is equal to ``School Number`` for this synthetic
    population — no cross-school duplicate row is needed here to prove the
    entity SHAPE; the collapse mechanism itself is unit-tested in
    tests/test_transform_students.py and exercised end-to-end (with an actual
    duplicate) by sd60myedbc's fixture above. The 8-vs-7-12 grade-scope
    widening is a config-value fact pinned in tests/test_config.py; grade-scope
    FILTERING itself is generically covered by tests/test_student_rostering_grades.py,
    so this population does not need its own grade-07 row to avoid a vacuous
    proof. ``Student Email`` DOES need its own column here, though — a missing
    field_map source column resolves to a silent blank (not an error; see
    src/config/models.py's DirectMapping.apply), so a fixture still carrying
    the base's ``Student email address`` column would leave the override
    proven only by inspection, not by a red test.
    """
    pd.DataFrame(
        {
            "Student Number": ["S001", "S002", "S003"],
            "Legal First Name": ["Alice", "Bob", "Charlie"],
            "Legal Surname": ["Smith", "Jones", "Brown"],
            "Date of birth": ["2010-01-15", "2009-06-20", "2011-03-10"],
            "Grade": ["3", "10", "12"],
            "School Number": ["100", "200", "200"],
            "Home School Number": ["100", "200", "200"],
            "Homeroom": ["A1", "C3", "C4"],
            "Previous school number": ["", "", ""],
            "Usual First Name": ["", "", ""],
            "Usual surname": ["", "", ""],
            "Student Email": ["alice@test.ca", "bob@test.ca", "charlie@test.ca"],
            "Enrolment Status": ["Active", "Active", "Active"],
            "Teacher Name": ["Ms. Harper", "Mrs. Liu", "Mr. Singh"],
            "Teacher ID": ["T001", "T003", "T004"],
        }
    ).to_csv(d / "StudentDemographicInformation.txt", index=False)
    _write_course_info(d, catalog=True)
    _write_course_history(d)
    _write_course_selection(d)


def _create_sd51attendance_inputs(d: Path) -> None:
    """SD51 attendance tier: ONLY the two HEADERLESS absence GDEs.

    This config narrows ``enabled_entities`` to StudentAttendance alone, so no
    rostering GDE is required — and none is written, which also pins that a
    config with no roster anchor is a legitimate delivery (see
    ``pipeline._delivery_integrity_fault``).
    """
    _write_daily_absences(d)
    _write_period_absences(d)


def _create_mbp_all_inputs(d: Path) -> None:
    """mbp_all: the 5 rostering entities PLUS CourseInfo + StudentCourses."""
    _create_myedbc_inputs(d, course_catalog=True)
    _write_course_history(d)
    _write_course_selection(d)


def _use_unity_enhanced_demographic(d: Path) -> None:
    """Unity's 2026-10-21 drop (DSYNC-34): the demographic export is the ENHANCED report under its
    own name, ``StudentDemographicEnhanced.txt``, carrying the real ``Student email address``.
    The canonical file is removed, so a config that still read it would fail on an absent file."""
    (d / "StudentDemographicInformation.txt").unlink()
    _write_student_demographic(d, "StudentDemographicEnhanced.txt")


#: The daily header row Unity's export echoes over the base's 18 injected names. Two names differ
#: from the base (`Absence Code AM/PM` for `Absent Code AM/PM` — the SD51 shape), so the extractor
#: still recognises it as a header (16 of 18) and drops it. Synthetic spellings, not the school's.
_UNITY_DAILY_HEADING: tuple[str, ...] = (
    "School Number",
    "Student Number",
    "Student Legal Last Name",
    "Student Legal First Name",
    "Grade",
    "Homeroom",
    "Teacher Name",
    "Absence Date",
    "Reason Code AM",
    "Sub Allocation Code AM",
    "Authorized Am",
    "Reason Code PM",
    "Sub Allocation Code PM",
    "Authorized Pm",
    "Absence Code AM",
    "Absence Code PM",
    "Teacher ID",
    "Portion Absent",
)


def _write_unity_absences(d: Path) -> None:
    """Unity's two absence exports (2026-10-29 shape): a daily file WITH a header row in the base's
    18-column layout, grades KF-12, and the headerful Enhanced period file (with a category the
    importer ignores, passed through).

    S001 (KF) full day -> 2 rows; S002 (08) full day -> 4 rows; S003 (12) half day -> 2 rows;
    S001 tardy -> 1 row; a blank-code row (portion 0) -> none. 9 daily rows. The period file
    adds S004's two periods (one ``E AUTH``) and S002's same-day period, which daily wins over.
    """
    rows = [
        ("100", "S001", "KF", "01-Oct-2026", "N", "A", "1.0000"),
        ("200", "S002", "08", "01-Oct-2026", "Y", "A", "1.0000"),
        ("200", "S003", "12", "02-Oct-2026", "N", "A", "0.5000"),
        ("100", "S001", "KF", "03-Oct-2026", "N", "T", "0.0000"),
        ("100", "S001", "KF", "06-Oct-2026", "", "", "0.0000"),
    ]
    lines = [",".join(_UNITY_DAILY_HEADING)]
    for school, student, grade, date, authorized, code, portion in rows:
        record = [school, student, "Last", "First", grade, "H1", "Teacher", date, "", "", authorized]
        record += ["", "", "", code, "", "T001", portion]
        lines.append(",".join(record))
    (d / "StudentDailyAbsences.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    pd.DataFrame(
        {
            "School Number": ["200", "200", "200"],
            "Student Number": ["S004", "S004", "S002"],
            "Student Legal Last Name": ["Last"] * 3,
            "Student Legal First Name": ["First"] * 3,
            "Grade": ["10", "10", "08"],
            "Homeroom": ["C4"] * 3,
            "Teacher Name": ["Teacher"] * 3,
            "Absence Date": ["02-Oct-2026", "02-Oct-2026", "01-Oct-2026"],
            "Course Code": ["ENG10", "MATH10", "SCI08"],
            "Absence Category": ["A", "E AUTH", "A-E"],
            "Absence Sub Allocation Code": [""] * 3,
            "Authorized Absence Code": [""] * 3,
            "Office Reason": [""] * 3,
            "Section Letter": ["A"] * 3,
            "Period Id": ["1", "2", "1"],
            "Teacher ID": ["T004"] * 3,
            "School Course Code": ["ENG10", "MATH10", "SCI08"],
            "Flavour": [""] * 3,
            "Master Timetable ID": ["M1", "M2", "M3"],
            "Schedule Term": ["S1"] * 3,
        }
    ).to_csv(d / "StudentPeriodAbsencesEnhanced.txt", index=False, header=True)


def _create_unitychristian_inputs(d: Path) -> None:
    """Standard MyEd BC file shape, with the ENHANCED emergency-contact export.

    The school's 2026-09-14 drop switched to the Enhanced contact report while
    KEEPING the canonical ``EmergencyContactInformation.txt`` filename, so the
    config needs no ``source_files`` override — only the guardian
    ``row_filters``. This builder therefore reuses the shared MyEd BC inputs and
    REPLACES just that one file with a version carrying the
    ``Parent Auth / Guardian`` flag.

    Both flag values are present on purpose: the ``N`` contact is a real
    non-guardian emergency contact WITH an email, so a config that lost the
    filter would still emit a populated row and pass every other assertion here.
    That row dropping is the only thing that proves the filter ran.
    """
    _create_myedbc_inputs(d)
    _use_unity_enhanced_demographic(d)
    _write_unity_absences(d)
    pd.DataFrame(
        {
            "Student Number": ["S001", "S002", "S002"],
            "First Name": ["John", "Mei", "Auntie"],
            "Last Name": ["Smith", "Wong", "Wong"],
            "Email Address": [_GUARDIAN_CONTACT_EMAIL, "mei@mail.com", _NON_GUARDIAN_CONTACT_EMAIL],
            "Parent Auth / Guardian": ["Y", "Y", "N"],
        }
    ).to_csv(d / "EmergencyContactInformation.txt", index=False)


#: The non-guardian contact the PLAIN report carries. A marker NAME, not an address: the
#: plain report has no email column to plant one in. It must reach NO output file — the
#: plain report cannot say who is a guardian, so Family is left out whole (plan 0053 S4).
_PLAIN_REPORT_MARKER = "Plainreportmarker"

#: The PLAIN Emergency Contact report's shape: 18 columns, and NEITHER of the two columns the
#: Enhanced report adds that Unity's Family reads — ``Email Address`` (the field map) and
#: ``Parent Auth / Guardian`` (the guardian ``row_filters``). The names are synthetic MyEd BC
#: spellings authored for this fixture (the school's real header row is never copied into
#: the repo); only the COUNT and the two absences are what the 2026-09-22 drop had.
_PLAIN_CONTACT_COLUMNS: tuple[str, ...] = (
    "School Number",
    "Student Number",
    "Student Legal Surname",
    "Student Legal First Name",
    "Grade",
    "Homeroom",
    "Contact Level Code",
    "Relationship",
    "First Name",
    "Last Name",
    "Home Phone",
    "Work Phone",
    "Cell Phone",
    "Address",
    "City",
    "Province",
    "Postal Code",
    "Living With",
)


def _create_unitychristian_plain_report_inputs(d: Path) -> None:
    """Unity's 2026-09-22 shape: the PLAIN contact report under the Enhanced report's name.

    The same shared MyEd BC inputs as :func:`_create_unitychristian_inputs` (its twin), with
    ``EmergencyContactInformation.txt`` replaced by an 18-column plain report that carries a
    guardian AND a planted non-guardian (:data:`_PLAIN_REPORT_MARKER`). Deliberately NOT in
    ``_DISTRICT_SETUP``: that sweep is one fixture per bundled config and pins the 20-config
    count; this is a second INPUT shape for one config, exercised by
    :class:`TestUnityPlainContactReport` and the entity-isolation tests.
    """
    _create_myedbc_inputs(d)
    _use_unity_enhanced_demographic(d)
    _write_unity_absences(d)
    rows = [
        ("100", "S001", "Smith", "Alice", "3", "A1", "1", "Father", "John", "Smith"),
        ("200", "S002", "Jones", "Bob", "10", "C3", "1", "Mother", "Mei", "Wong"),
        ("200", "S002", "Jones", "Bob", "10", "C3", "5", "Family Friend", _PLAIN_REPORT_MARKER, "Nonguardian"),
    ]
    frame = pd.DataFrame(
        [row + ("555-0100", "", "", "1 Main St", "Chilliwack", "BC", "V2P 0A0", "Y") for row in rows],
        columns=list(_PLAIN_CONTACT_COLUMNS),
    )
    assert len(frame.columns) == 18
    assert {"Email Address", "Parent Auth / Guardian"}.isdisjoint(frame.columns)
    frame.to_csv(d / "EmergencyContactInformation.txt", index=False)


def _create_sd67_inputs(d: Path) -> None:
    """sd67myedbc: the mbp_all file set with SD67's ENHANCED demographic export.

    The district sends ``StudentDemographicEnhanced.txt`` (DSYNC-38) rather than the base's
    ``StudentDemographicInformation.txt``; everything else is canonical MyEd BC.
    Writing the file under the district's OWN name — rather than reusing the
    canonical one — is what proves the config's three ``source_files`` overrides
    (Students, Classes, Enrollments) all landed: miss any one of them and that
    entity reads an absent file, which yields an EMPTY frame rather than an
    error, so only a run over the renamed input can catch it.
    """
    _create_mbp_all_inputs(d)
    (d / "StudentDemographicInformation.txt").unlink()
    _write_student_demographic(d, "StudentDemographicEnhanced.txt")
    # Family (DSYNC-25): the district's contact export is the NON-Enhanced one, with no
    # email column; the parent export beside it is what Family reads. Leaving the
    # email-less contacts file IN the folder is what proves the override landed — read
    # by mistake, it would exclude every contact and Family would come out empty.
    contacts = d / "EmergencyContactInformation.txt"
    pd.read_csv(contacts, dtype=str).drop(columns=["Email Address"]).to_csv(contacts, index=False)
    _write_sd67_parent_information(d)


#: SD67's real ``ParentInformation`` header row (DSYNC-25), verbatim and in order.
SD67_PARENT_INFORMATION_HEADER: tuple[str, ...] = (
    "School Number",
    "Student Number",
    "Student Legal Last Name",
    "Student Legal First Name",
    "Grade",
    "Homeroom",
    "User Name",
    "Surname",
    "First Name",
    "Prefix",
    "Parent Type",
    "Parent Type Description",
    "Business Phone",
    "Business Phone Extension",
    "Home Phone",
    "Cellular Phone",
    "Email Address",
    "Place of Employment",
    "Apartment",
    "Street Number",
    "Street Name",
    "Community",
    "Postal Code",
    "Rural Code",
    "Postal Box",
    "Lot Number",
    "Concession Number",
    "Mailing Address",
    "Custody Status",
    "Home Language",
    "Living With Student",
    "RR Number / PO Box",
)


def _write_sd67_parent_information(d: Path) -> None:
    """The :func:`_write_family` contacts (S001 + S002) under SD67's full parent-export header.

    The student's own legal names sit beside the parent's ``Surname`` / ``First Name``, so a
    mapping that read the wrong name column would put the PUPIL's name on the family row.
    """
    rows = {column: ["", ""] for column in SD67_PARENT_INFORMATION_HEADER}
    rows.update(
        {
            "School Number": ["100", "200"],
            "Student Number": ["S001", "S002"],
            "Student Legal Last Name": ["Smith", "Jones"],
            "Student Legal First Name": ["Alice", "Bob"],
            "Surname": ["Smith", "Wong"],
            "First Name": ["John", "Mei"],
            "Parent Type": ["F", "M"],
            "Email Address": ["john@mail.com", "mei@mail.com"],
        }
    )
    pd.DataFrame(rows, columns=list(SD67_PARENT_INFORMATION_HEADER)).to_csv(d / "ParentInformation.txt", index=False)


def _create_sd75_inputs(d: Path) -> None:
    """sd75myedbc: the mbp_all file set with a population that STRADDLES its split.

    Mission homerooms K-6 and timetables 7-12, one grade lower than the base. The
    shared fixture is grades 3 / 10 / 12, which sits entirely clear of that boundary —
    so every assertion about the split would pass whether it fell after grade 6 or
    after grade 7. This moves two students to grades 6 and 7, on either side of the
    line, which is the only population that can tell the two configs apart.
    """
    _create_mbp_all_inputs(d)
    for filename, grade_col in (("StudentDemographicInformation.txt", "Grade"), ("StudentSchedule.txt", "Grade")):
        frame = pd.read_csv(d / filename, dtype=str)
        frame.loc[frame.index[0], grade_col] = "6"
        frame.loc[frame.index[1], grade_col] = "7"
        frame.to_csv(d / filename, index=False)


def _create_sd83_inputs(d: Path) -> None:
    """sd83myedbc: the mbp_all file set with SD83's own STAFF header shape.

    It reused ``_create_mbp_all_inputs`` until 2026-09-14, when the district's
    Prefix-stated roles + active-staff filters made the input shape a real
    difference rather than a business-logic one (the rest of its overrides —
    homeroom grades, course-grade floor, blanked DOB — still are).
    """
    _create_mbp_all_inputs(d)
    _write_sd83_staff(d)


def _create_mbp_core_inputs(d: Path) -> None:
    """mbp_core: Students + the two course CSVs — no schedule, staff or contacts."""
    _write_student_demographic(d, "StudentDemographicInformation.txt")
    _write_course_info(d, catalog=True)
    _write_course_history(d)
    _write_course_selection(d)


def _create_mbponly_inputs(d: Path) -> None:
    """mbponly: REUSE the committed fixtures its own e2e test owns.

    ``tests/snapshots/mbp_input/`` is the single source of the myBlueprint+ GDE
    fixture data (``tests/test_pipeline_e2e_mbponly.py`` owns the path constant);
    copying it in — rather than authoring a second synthetic copy, or pointing the
    run at the shared dir — keeps every config in this sweep on the same
    build-an-isolated-input-dir shape while leaving the committed fixtures
    read-only.
    """
    for name in ("CourseInformation.txt", "StudentCourseHistory.txt", "StudentCourseSelection.txt"):
        shutil.copy2(MBP_GDE_DIR / name, d / name)


_DISTRICT_SETUP = {
    "myedbc": _create_myedbc_inputs,
    "sd40myedbc": _create_sd40_inputs,
    "sd45myedbc": _create_sd45_inputs,
    "sd48myedbc": _create_sd48_inputs,
    "sd51myedbc": _create_sd51_inputs,
    "sd54myedbc": _create_sd54_inputs,
    "sd60myedbc": _create_sd60_inputs,
    "sd74myedbc": _create_sd74_inputs,
    "sd51attendance": _create_sd51attendance_inputs,
    "sd83myedbc": _create_sd83_inputs,
    # Phase-2 migration districts (2026-08-31): standard MyEd BC file shape.
    # The full-tier configs ride the mbp_all fixture (sd27's 8-12 student scope
    # keeps S002/S003 and drops the grade-3 S001 — the shared family fixture
    # carries an S002 row so Family stays non-empty for it); sd38 is the
    # mbp_core shape (Students + the two course feeds), moved there 2026-09-08
    # when its enabled_entities dropped the SpacesEDU rostering entities and its
    # student scope widened to 7-12. SD10 left mbp_core for the full tier on
    # 2026-09-15 and so moved onto the mbp_all fixture — it needs the rostering
    # GDEs (schedule, staff, emergency contacts, class info) the mbp_core
    # builder does not write.
    "sd27myedbc": _create_mbp_all_inputs,
    "sd67myedbc": _create_sd67_inputs,
    "sd69myedbc": _create_mbp_all_inputs,
    "sd71myedbc": _create_mbp_all_inputs,
    "sd75myedbc": _create_sd75_inputs,
    "sd10myedbc": _create_mbp_all_inputs,
    "sd38myedbc": _create_sd38_inputs,
    # Unity Christian School: standard MyEd BC file shape. Its grade-8 homerooms
    # and generated emails are config facts the shared fixture exercises; its
    # guardian row_filter needs the Enhanced contact columns, which is the one
    # thing its own builder adds.
    "unitychristianmyedbc": _create_unitychristian_inputs,
    "mbp_all": _create_mbp_all_inputs,
    "mbp_core": _create_mbp_core_inputs,
    "mbponly": _create_mbponly_inputs,
}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(
    params=list(_DISTRICT_SETUP.keys()),
    ids=list(_DISTRICT_SETUP.keys()),
    scope="module",
)
def district_output(request, tmp_path_factory):
    """Run the pipeline for one district and return (sis_type, output_dir).

    This is a MODULE-scoped fixture, so it runs during setup BEFORE the function-scoped
    ``isolated_user_profile`` autouse fixture is active. ``run_pipeline`` now writes a
    run record to the store via ``paths.user_data_dir()``, so redirect that seam into
    this fixture's own tmp dir here too — otherwise a module-scoped run would write the
    REAL ``history.db`` (the isolation canary would catch it). The CSV output goes to the
    explicit ``output_dir``, so the SpacesEDU schema / SD74 snapshot is unaffected.
    """
    sis = request.param
    d = tmp_path_factory.mktemp(f"contract_{sis}")
    input_dir = d / "input"
    output_dir = d / "output"
    input_dir.mkdir()
    output_dir.mkdir()
    _DISTRICT_SETUP[sis](input_dir)
    mp = pytest.MonkeyPatch()
    mp.setattr("src.utils.paths.user_data_dir", lambda: d / ".districtsync")
    try:
        main(sis, str(input_dir), str(output_dir))
    finally:
        mp.undo()
    return sis, output_dir, input_dir


# ---------------------------------------------------------------------------
# Contract tests
# ---------------------------------------------------------------------------


def _skip_unless_emitted(sis: str, *entities: str) -> None:
    """Skip when this config's expected output does not include ``entities``.

    An entity-shaped assertion (Staff roles, enrollment orphans, …) is simply
    inapplicable to a config that does not emit that entity — e.g. mbponly emits
    no roster at all. Keyed off :data:`EXPECTED_ENTITIES` so the skip can never
    disagree with what the run is asserted to have produced.
    """
    absent = [e for e in entities if e not in EXPECTED_ENTITIES[sis]]
    if absent:
        pytest.skip(f"[{sis}] does not emit {', '.join(absent)}")


def _order_failure_message(sis: str, entity: str, actual: list[str]) -> str:
    expected = OUTPUT_SCHEMA[entity]
    missing = [c for c in expected if c not in actual]
    unexpected = [c for c in actual if c not in expected]
    return (
        f"[{sis}] {entity}.csv does not match the published output contract.\n"
        f"  expected (order matters): {expected}\n"
        f"  actual:                   {actual}\n"
        f"  missing: {missing or 'none'} | unexpected: {unexpected or 'none'}\n"
        f"  The authority for this column set AND its order is {ORDER_AUTHORITY}\n"
        f"  Emitted columns are treated as POSITIONAL: order-sensitivity is ESTABLISHED IN CODE\n"
        f"  for StudentAttendance (see src/etl/transformers/student_attendance.py) and NOT\n"
        f"  confirmed with the partner for the rostering / course feeds, so we pin the\n"
        f"  emitted order and require importer re-confirmation before changing it — this is\n"
        f"  a partner-visible change that MAY be rejected or silently mis-read.\n"
        f"  A red order test is a partner-visible contract change requiring importer "
        f"re-confirmation, not a test edit."
    )


@pytest.mark.integration
class TestOutputSchemaContract:
    def test_exactly_the_expected_csvs_are_emitted(self, district_output):
        """The run leaves EXACTLY the expected entity CSVs on disk — no more, no less.

        Both directions matter: a missing file is a broken delivery, and an
        unexpected one means a config emitted an entity nobody asked for (the
        `_base`-inheritance hazard behind the stale-output archival rule).
        """
        sis, out, _ = district_output
        produced = {p.stem for p in _entity_csvs(out)}
        expected = set(EXPECTED_ENTITIES[sis])
        assert produced == expected, (
            f"[{sis}] emitted {sorted(produced)}, expected exactly {sorted(expected)} "
            f"(missing {sorted(expected - produced) or 'none'}; "
            f"unexpected {sorted(produced - expected) or 'none'})"
        )
        # DSYNC-57: the rostering CSVs sit in csv/ and are bundled into ONE Advanced CSV zip
        # at the top level; the standalone feeds stay beside it, never inside it.
        rostering = {f"{e}.csv" for e in expected if not output_layout.is_standalone(f"{e}.csv")}
        zips = output_layout.acsv_zips(out)
        if rostering:
            assert [z.name for z in zips] == [output_layout.acsv_zip_name(sis)], f"[{sis}] zips: {zips}"
            assert output_layout.zip_member_names(zips[0]) == rostering
            assert (out / output_layout.ROSTERING_SUBDIR).is_dir()
        else:
            assert zips == [], f"[{sis}] a standalone-only config must write no Advanced CSV zip"

    def test_column_order_matches_contract(self, district_output):
        """EXACT column order per emitted entity — set equality is not enough.

        Emitted columns are treated as POSITIONAL: order-sensitivity is CONFIRMED
        for StudentAttendance (``src/etl/transformers/student_attendance.py``) and
        NOT yet confirmed with the partner for the rostering / course feeds, so we
        pin the emitted order and require importer re-confirmation before changing
        it. A membership-only assertion would pass straight through a reorder.

        EVERY mismatching entity is reported, not just the first — a config whose
        output drifted in three entities should say so in one run.
        """
        sis, out, _ = district_output
        failures = []
        for entity in sorted(EXPECTED_ENTITIES[sis]):
            df = pd.read_csv(output_layout.csv_path(out, DataLoader.csv_filename(entity)), encoding="utf-8-sig")
            actual = list(df.columns)
            if actual != OUTPUT_SCHEMA[entity]:
                failures.append(_order_failure_message(sis, entity, actual))
        assert not failures, "\n\n".join(failures)

    def test_staff_role_values(self, district_output):
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        df = pd.read_csv(output_layout.csv_path(out, "Staff.csv"), encoding="utf-8-sig")
        bad = set(df["Role"].dropna().unique()) - VALID_STAFF_ROLES
        assert not bad, f"[{sis}] Staff.csv has invalid Role values: {bad}"

    def test_staff_excludes_departed_staff(self, district_output):
        """A staff member marked "Inactive" in the GDE never reaches Staff.csv.

        The exclusion is data-driven, not per-district config, so this holds for
        EVERY emitting config — including any added later. Twinned with
        ``test_staff_keeps_active_staff`` so a filter that dropped everyone (or
        a fixture that lost its status column) cannot pass both.
        """
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        df = pd.read_csv(output_layout.csv_path(out, "Staff.csv"), encoding="utf-8-sig")
        shipped = set(df["User ID"].dropna().astype(str))
        assert _DEPARTED_TEACHER_ID not in shipped, (
            f"[{sis}] Staff.csv ships departed staff {_DEPARTED_TEACHER_ID} — "
            f"an Inactive employee would become an active SpacesEDU user."
        )

    def test_staff_never_publishes_an_administrator_from_a_teaching_flag(self, district_output):
        """No teaching flag, at any district, may produce an administrator.

        The blanket this replaced granted a real SpacesEDU privilege level to
        between 19% and 60% of the staff each district delivered. Only a config
        whose export STATES the role may emit it — sd83myedbc, via
        ``normalize_staff_role`` over its repurposed ``Prefix``.
        """
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        df = pd.read_csv(output_layout.csv_path(out, "Staff.csv"), encoding="utf-8-sig")
        roles = set(df["Role"].dropna().astype(str).str.strip().str.lower())
        if sis == "sd83myedbc":
            assert "administrator" in roles, "sd83 states roles outright and must still emit them"
            return
        assert "administrator" not in roles, (
            f"[{sis}] Staff.csv published an administrator, but this config derives Role from a "
            f"teaching FLAG — which says who teaches, never who administers."
        )

    def test_staff_excludes_an_employee_whose_role_the_export_does_not_state(self, district_output):
        """The support-staff row is currently employed and holds no section, so
        there is nothing to publish: not an administrator, and not a blank Role."""
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        df = pd.read_csv(output_layout.csv_path(out, "Staff.csv"), encoding="utf-8-sig")
        shipped = set(df["User ID"].dropna().astype(str))
        assert _SUPPORT_STAFF_ID not in shipped, (
            f"[{sis}] Staff.csv ships an employee whose role the export never states"
        )

    def test_teacher_enrollments_reference_published_staff(self, district_output):
        """The zero-orphan pairing, for EVERY emitting district.

        Was parametrized to sd83myedbc alone — the one config that does NOT use
        `map_role`, so it exercised none of the mechanism that now decides which
        staff ship. Teacher enrollment rows are deliberately not roster-filtered
        (`enrollments.py`), so narrowing Staff.csv is the thing that can orphan
        them, and this is where that surfaces rather than at the partner's
        ingest.
        """
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        _skip_unless_emitted(sis, "Enrollments")
        staff_ids = set(_read_output(out, "Staff")["User ID"].astype(str))
        enrollments = _read_output(out, "Enrollments")
        teachers = enrollments[enrollments["Role"].astype(str) == "teacher"]
        assert not teachers.empty, f"[{sis}] no teacher enrollments at all — the pairing is vacuous"
        orphans = set(teachers["User ID"].astype(str)) - staff_ids
        assert not orphans, f"[{sis}] {len(orphans)} teacher enrollment(s) reference staff absent from Staff.csv"

    def test_staff_keeps_active_staff(self, district_output):
        """The positive twin: the exclusion narrows, it does not empty."""
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Staff")
        df = pd.read_csv(output_layout.csv_path(out, "Staff.csv"), encoding="utf-8-sig")
        shipped = set(df["User ID"].dropna().astype(str))
        assert "T001" in shipped, f"[{sis}] Staff.csv dropped an Active staff member"

    @staticmethod
    def _fixture_supplies_a_non_guardian(input_dir: Path) -> bool:
        """Did THIS district's fixture plant the non-guardian contact?

        Keyed on the INPUT the run actually consumed, never on the config's own
        ``row_filters``. That direction is the whole point: a config-keyed skip
        would make deleting the filter turn this assertion OFF instead of RED,
        which is the vacuous green the contract tests exist to prevent. Configs
        whose fixture plants no non-guardian (most of them) skip honestly —
        there is nothing for them to exclude.
        """
        return any(
            _NON_GUARDIAN_CONTACT_EMAIL in f.read_text(encoding="utf-8", errors="ignore")
            for f in input_dir.iterdir()
            if f.is_file()
        )

    def test_family_excludes_non_guardian_contacts(self, district_output):
        """A contact the GDE does NOT mark as a guardian never reaches Family.csv.

        This is the only assertion that proves a Family ``row_filters`` actually
        ran: the fixture's non-guardian carries a populated email, so losing the
        filter emits a well-formed row that every other test here accepts. The
        cost of that silent regression is shipping a doctor's or a family
        friend's contact details to the vendor as a parent account.
        """
        sis, out, input_dir = district_output
        _skip_unless_emitted(sis, "Family")
        if not self._fixture_supplies_a_non_guardian(input_dir):
            pytest.skip(f"[{sis}] fixture plants no non-guardian contact")
        df = pd.read_csv(output_layout.csv_path(out, "Family.csv"), encoding="utf-8-sig")
        shipped = set(df["Email"].dropna().astype(str))
        assert _NON_GUARDIAN_CONTACT_EMAIL not in shipped, (
            f"[{sis}] Family.csv ships a contact the GDE does not mark as a guardian. "
            f"The Family row_filters did not run — check that the config still declares "
            f"one and that its column name matches the export."
        )

    def test_family_keeps_guardian_contacts(self, district_output):
        """The positive twin: the filter narrows Family.csv, it does not empty it."""
        sis, out, input_dir = district_output
        _skip_unless_emitted(sis, "Family")
        if not self._fixture_supplies_a_non_guardian(input_dir):
            pytest.skip(f"[{sis}] fixture plants no non-guardian contact")
        df = pd.read_csv(output_layout.csv_path(out, "Family.csv"), encoding="utf-8-sig")
        shipped = set(df["Email"].dropna().astype(str))
        assert _GUARDIAN_CONTACT_EMAIL in shipped, (
            f"[{sis}] Family.csv dropped an authorized guardian — a filter that keeps "
            f"nobody delivers no parent accounts at all."
        )

    def test_enrollment_role_values(self, district_output):
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Enrollments")
        df = pd.read_csv(output_layout.csv_path(out, "Enrollments.csv"), encoding="utf-8-sig")
        bad = set(df["Role"].dropna().unique()) - VALID_ENROLLMENT_ROLES
        assert not bad, f"[{sis}] Enrollments.csv has invalid Role values: {bad}"

    def test_class_ids_contain_school_year(self, district_output):
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Classes")
        classes = pd.read_csv(output_layout.csv_path(out, "Classes.csv"), encoding="utf-8-sig")
        ids = classes["Class ID"].dropna().astype(str)
        assert any("_20" in cid for cid in ids), f"[{sis}] No Class ID contains a school year suffix"

    def test_students_grade_is_ceds_format(self, district_output):
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Students")
        students = pd.read_csv(output_layout.csv_path(out, "Students.csv"), encoding="utf-8-sig", dtype=str)
        grades = students["Grade"].dropna()
        # CEDS grades are 2-char strings (e.g. "03", "KG") or special values
        invalid = [g for g in grades if len(str(g)) > 5]
        assert not invalid, f"[{sis}] Students.csv has unexpectedly long Grade values: {invalid}"

    def test_every_enrollment_class_exists_in_classes(self, district_output):
        """Every Class ID referenced in Enrollments.csv must exist in Classes.csv.

        Regression guard for the blended-class orphan bug: detected blended
        classes must always be written to Classes.csv before Enrollments
        references them.
        """
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Classes", "Enrollments")
        classes = pd.read_csv(output_layout.csv_path(out, "Classes.csv"), encoding="utf-8-sig", dtype=str)
        enrollments = pd.read_csv(output_layout.csv_path(out, "Enrollments.csv"), encoding="utf-8-sig", dtype=str)
        class_ids = set(classes["Class ID"].dropna().astype(str))
        enrolled_ids = set(enrollments["Class ID"].dropna().astype(str))
        orphans = enrolled_ids - class_ids
        assert not orphans, (
            f"[{sis}] {len(orphans)} Class IDs in Enrollments.csv are not defined in Classes.csv: {sorted(orphans)[:5]}"
        )

    def test_no_empty_user_ids_in_enrollments(self, district_output):
        """Every Enrollments row must have a non-empty User ID.

        Regression guard for SD40 FY2026: blended detection was grouping
        teacherless sections into fake blends and emitting teacher rows
        with empty User ID, which the partner's pre-upload validator
        rejects with 'Missing required Field:userId'.
        """
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Enrollments")
        enrollments = pd.read_csv(output_layout.csv_path(out, "Enrollments.csv"), encoding="utf-8-sig", dtype=str)
        user_ids = enrollments["User ID"].fillna("").astype(str).str.strip().str.lower()
        blank = enrollments[(user_ids == "") | (user_ids == "nan")]
        assert blank.empty, (
            f"[{sis}] {len(blank)} Enrollments rows have empty/nan User ID. Sample: {blank.head(3).to_dict('records')}"
        )

    def test_no_empty_class_ids_in_enrollments(self, district_output):
        """Every Enrollments row must have a non-empty Class ID."""
        sis, out, _ = district_output
        _skip_unless_emitted(sis, "Enrollments")
        enrollments = pd.read_csv(output_layout.csv_path(out, "Enrollments.csv"), encoding="utf-8-sig", dtype=str)
        class_ids = enrollments["Class ID"].fillna("").astype(str).str.strip().str.lower()
        blank = enrollments[(class_ids == "") | (class_ids == "nan")]
        assert blank.empty, f"[{sis}] {len(blank)} Enrollments rows have empty/nan Class ID"

    def test_every_emitted_rostering_file_carries_every_required_value(self, district_output):
        """Plan 0053 S13d: every column SpacesEDU REQUIRES (``required_fields.REQUIRED_OUTPUT_FIELDS``)
        is PRODUCED by every bundled config's rostering outputs, and no delivered row carries one
        blank — a row missing one is left out and counted, never shipped. Derived from the code's
        table, over every config's contract fixture; the configs that emit no rostering file
        (``mbponly``, ``sd51attendance``) have nothing to check and say so."""
        sis, out, _ = district_output
        emitted = [entity for entity in REQUIRED_OUTPUT_FIELDS if entity in EXPECTED_ENTITIES[sis]]
        if not emitted:
            pytest.skip(f"[{sis}] emits no SpacesEDU rostering file")
        for entity in emitted:
            frame = pd.read_csv(
                output_layout.csv_path(out, f"{entity}.csv"), encoding="utf-8-sig", dtype=str, keep_default_na=False
            )
            required = REQUIRED_OUTPUT_FIELDS[entity]
            assert set(required) <= set(frame.columns), (
                f"[{sis}] {entity}.csv lacks {set(required) - set(frame.columns)}"
            )
            assert len(frame) > 0, f"[{sis}] {entity}.csv has no rows — the check would be vacuous"
            blanks = {column: int(is_blank_series(frame[column]).sum()) for column in required}
            assert not any(blanks.values()), f"[{sis}] {entity}.csv ships blank required values: {blanks}"


# ---------------------------------------------------------------------------
# On-disk encoding contract (the per-entity BOM rule)
#
# Right-sized to ONE end-to-end byte assertion per encoding class rather than
# one per config × entity: the two SD51 tiers cover them between them —
# sd51myedbc for the BOM class, sd51attendance (attendance ALONE, so no rostering
# file can mask a BOM on its only CSV) for the no-BOM class. The unit-level pins on
# `DataLoader.csv_encoding` live in tests/test_loader.py; the policy test below
# ties that SSOT to this module's contract statement.
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestOnDiskEncodingContract:
    @pytest.mark.parametrize("district_output", ["sd51myedbc"], indirect=True)
    def test_rostering_csv_starts_with_the_excel_bom(self, district_output):
        """Rostering CSVs are utf-8-SIG so districts can open them in Excel unmangled."""
        sis, out, _ = district_output
        head = output_layout.csv_path(out, "Students.csv").read_bytes()[: len(UTF8_BOM)]
        assert head == UTF8_BOM, f"[{sis}] Students.csv must start with the UTF-8 BOM, got {head!r}"

    @pytest.mark.parametrize("district_output", ["sd51attendance"], indirect=True)
    def test_student_attendance_csv_has_no_bom(self, district_output):
        """StudentAttendance is plain utf-8: SpacesEDU's attendance importer treats a
        BOM as part of the case-sensitive first header and rejects the file
        ("Unexpected file" + cascading "Invalid date format")."""
        sis, out, _ = district_output
        head = output_layout.csv_path(out, "StudentAttendance.csv").read_bytes()[: len(b"School Number")]
        assert not head.startswith(UTF8_BOM), f"[{sis}] StudentAttendance.csv must NOT carry a BOM"
        assert head == b"School Number", (
            f'[{sis}] StudentAttendance.csv must begin with the bare first header b"School Number", got {head!r}'
        )


def test_loader_encoding_policy_matches_the_contract():
    """`DataLoader.csv_encoding` (the code SSOT) agrees with the contract's BOM rule
    for every entity in the schema — so the byte assertions above and the writer
    can never drift apart."""
    for entity in OUTPUT_SCHEMA:
        expected = "utf-8" if entity in NO_BOM_ENTITIES else "utf-8-sig"
        assert DataLoader.csv_encoding(entity) == expected, (
            f"{entity}: loader writes {DataLoader.csv_encoding(entity)!r}, contract says {expected!r} "
            f"(see {ORDER_AUTHORITY} -> BOM matrix)"
        )


def test_pack_smoke_rostering_entities_match_the_expected_entity_table():
    """The release-gate exe smoke must not drift from the contract table.

    `scripts/ci_flet_pack_smoke.py` runs the packed exe against the SD74 fixture
    and asserts a hardcoded rostering-entity list. `EXPECTED_ENTITIES` is the
    single expectation source, so the smoke's list is pinned to it here — adding
    an entity to SD74's output without updating the smoke would otherwise leave
    the release gate silently checking the old set.

    The anchor is deliberately `EXPECTED_ENTITIES["sd74myedbc"]`, not
    `contract_schema.ROSTERING_ENTITIES` (they are the same object today, by
    identity). The latter names the 5-CSV rostering SET; the smoke asserts what
    the RELEASE artifact must produce for SD74. Re-anchoring to it would mean a
    future shrink of this module's SD74 fixture silently demanded the release
    gate shrink with it.
    """
    assert frozenset(smoke._ROSTERING_ENTITIES) == EXPECTED_ENTITIES["sd74myedbc"], (
        f"ci_flet_pack_smoke._ROSTERING_ENTITIES={sorted(smoke._ROSTERING_ENTITIES)} disagrees with "
        f"EXPECTED_ENTITIES['sd74myedbc']={sorted(EXPECTED_ENTITIES['sd74myedbc'])}"
    )


def test_the_sweep_covers_every_bundled_config():
    """EVERY bundled config is swept, and the two module tables agree on the set.

    ``available_configs`` is the discovery SSOT the CI validate step derives from,
    so a newly bundled mapping lands in this contract sweep by turning this test
    red — never by being silently uncovered. Scoped to the BUNDLED dir so a
    developer's user-dir override cannot make the assertion drift.
    """
    from src.config.loader import available_configs
    from src.utils.paths import bundle_mappings_dir

    bundled = set(available_configs(bundle_mappings_dir()))
    assert set(_DISTRICT_SETUP) == bundled, (
        f"contract sweep covers {sorted(_DISTRICT_SETUP)}, bundled configs are {sorted(bundled)}"
    )
    assert set(EXPECTED_ENTITIES) == bundled, (
        f"EXPECTED_ENTITIES covers {sorted(EXPECTED_ENTITIES)}, bundled configs are {sorted(bundled)}"
    )


def test_expected_entities_track_active_entities():
    """EXPECTED_ENTITIES' VALUES are pinned to the real configs — both erosion
    directions closed.

    ``test_the_sweep_covers_every_bundled_config`` pins the table's KEYS; this
    pins its VALUES, so the frozensets cannot quietly drift from what the configs
    actually enable:

    * (i) expected ⊆ active — the table can never claim a CSV the config does not
      even enable;
    * (ii) active − expected must equal the config's DECLARED gap — deleting an
      entity from a frozenset to make a red test green now fails HERE, and a new
      config that enables an entity whose sources no fixture supplies fails here
      too (declare it in :data:`DELIBERATELY_UNCOVERED`, with the reason, or give
      the fixture its sources);
    * (iii) expected ⊆ OUTPUT_SCHEMA — an entity in the table with no schema
      would otherwise surface as a bare ``KeyError`` inside the order sweep.

    A deliberate gap is therefore always a declared, reviewed line in
    :data:`DELIBERATELY_UNCOVERED` (empty today) rather than an unexplained absence.
    """
    from src.config.loader import load_config

    for sis, expected in sorted(EXPECTED_ENTITIES.items()):
        active = load_config(sis).active_entities()
        declared_gap = DELIBERATELY_UNCOVERED.get(sis, frozenset())

        assert expected <= active, (
            f"[{sis}] EXPECTED_ENTITIES lists {sorted(expected - active)}, which the config "
            f"does not enable (active: {sorted(active)})"
        )
        assert (active - expected) == declared_gap, (
            f"[{sis}] the gap between active_entities and EXPECTED_ENTITIES is "
            f"{sorted(active - expected)}, but DELIBERATELY_UNCOVERED declares "
            f"{sorted(declared_gap)}. Either supply that entity's source files in this "
            f"module's fixture builder, or declare the gap (with its reason) in "
            f"DELIBERATELY_UNCOVERED — never by shrinking an EXPECTED_ENTITIES value."
        )
        assert expected <= set(OUTPUT_SCHEMA), (
            f"[{sis}] EXPECTED_ENTITIES lists {sorted(expected - set(OUTPUT_SCHEMA))}, which has "
            f"no OUTPUT_SCHEMA entry — add its contract columns (in emitted order) first"
        )


# ---------------------------------------------------------------------------
# Per-district quirk pins
#
# Each test indirect-parametrizes `district_output` to ONE district, so pytest
# reuses that district's module-scoped run WITHIN a param block — but it re-enters
# the default param between indirect blocks, so the module is NOT 11 runs: it is
# ~6 extra ones (measured with `--setup-show`: 17 fixture setups for 11 params,
# ~1-2s). Cheap, and still far below the per-test cost without the module scope.
# ---------------------------------------------------------------------------


def _read_output(out: Path, entity: str) -> pd.DataFrame:
    return pd.read_csv(output_layout.csv_path(out, f"{entity}.csv"), encoding="utf-8-sig", dtype=str)


def _assert_mt_excluded(out: Path, mt_id: str) -> None:
    """No Classes/Enrollments row may reference the excluded section's MT ID."""
    for entity in ("Classes", "Enrollments"):
        ids = _read_output(out, entity)["Class ID"].dropna().astype(str)
        offenders = [cid for cid in ids if cid.startswith(f"{mt_id}_")]
        assert not offenders, f"{entity}.csv contains excluded ATT section {mt_id}: {offenders}"


@pytest.mark.integration
class TestDistrictQuirks:
    # ---- SD40: headerless schedule + ATT exclusions + generated emails ----

    @pytest.mark.parametrize("district_output", ["sd40myedbc"], indirect=True)
    def test_sd40_headerless_schedule_columns_injected(self, district_output):
        """The header-free schedule CSV must load via the YAML `headers` block —
        proven by subject classes keyed on its Master Timetable ID column."""
        _, out, _ = district_output
        ids = set(_read_output(out, "Classes")["Class ID"].dropna())
        assert any(cid.startswith("MT002_") for cid in ids), f"Expected MT002_<year> class, got {sorted(ids)}"
        assert any(cid.startswith("MT003_") for cid in ids)

    @pytest.mark.parametrize("district_output", ["sd40myedbc"], indirect=True)
    def test_sd40_att_bookkeeping_sections_excluded(self, district_output):
        _, out, _ = district_output
        _assert_mt_excluded(out, "MT900")

    @pytest.mark.parametrize("district_output", ["sd40myedbc"], indirect=True)
    def test_sd40_generated_newwestschools_emails(self, district_output):
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert set(students["Email Address"]) == {
            "s001@newwestschools.ca",
            "s002@newwestschools.ca",
            "s003@newwestschools.ca",
        }

    # ---- SD51: plain inheritance + generated emails ----

    @pytest.mark.parametrize("district_output", ["sd51myedbc"], indirect=True)
    def test_sd51_generated_sd51_emails(self, district_output):
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert set(students["Email Address"]) == {
            "s001@sd51.bc.ca",
            "s002@sd51.bc.ca",
            "s003@sd51.bc.ca",
        }

    # ---- SD67: ENHANCED demographic export + generated emails ----

    @pytest.mark.parametrize("district_output", ["sd67myedbc"], indirect=True)
    def test_sd67_generated_sd67_emails(self, district_output):
        """The district's demographic export has inconsistent email entry, so every
        address is generated from the student number instead of read per-row."""
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert set(students["Email Address"]) == {
            "s001@sd67.bc.ca",
            "s002@sd67.bc.ca",
            "s003@sd67.bc.ca",
        }

    @pytest.mark.parametrize("district_output", ["sd67myedbc"], indirect=True)
    def test_sd67_emits_family_from_the_parent_information_export(self, district_output):
        """DSYNC-25: SD67's Family comes from ``ParentInformation.txt``.

        The 2026-09-22 run that shipped without `Family.csv` traced to the district's
        NON-Enhanced contact export, which has no email column, so every contact was
        excluded. The fixture keeps that email-less file in the folder, so a populated
        Email here can only have come from the parent export, and the parent's
        ``Surname`` (not the pupil's legal surname beside it) is the Last Name.
        """
        _, out, _ = district_output
        family = _read_output(out, "Family").sort_values("Student User ID").reset_index(drop=True)
        assert family[["Student User ID", "First Name", "Last Name", "Email"]].to_dict("records") == [
            {"Student User ID": "S001", "First Name": "John", "Last Name": "Smith", "Email": "john@mail.com"},
            {"Student User ID": "S002", "First Name": "Mei", "Last Name": "Wong", "Email": "mei@mail.com"},
        ]
        assert set(family["Student User ID"]) <= set(_read_output(out, "Students")["Student Number"])

    # ---- SD54: withdraw-date-only active detection + surname.firstname emails ----

    @pytest.mark.parametrize("district_output", ["sd54myedbc"], indirect=True)
    def test_sd54_generated_surname_dot_usual_first_emails(self, district_output):
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert set(students["Email Address"]) == {
            "smith.ali@sd54.bc.ca",
            "jones.rob@sd54.bc.ca",
            "brown.chuck@sd54.bc.ca",
        }

    @pytest.mark.parametrize("district_output", ["sd54myedbc"], indirect=True)
    def test_sd54_withdraw_date_fallback_drops_student(self, district_output):
        """SD54's demographic has no status column — a past withdraw date must
        drop the student via the date-only fallback."""
        _, out, _ = district_output
        user_ids = set(_read_output(out, "Students")["User ID"])
        assert "S004" not in user_ids
        assert {"S001", "S002", "S003"} == user_ids

    @pytest.mark.parametrize("district_output", ["sd54myedbc"], indirect=True)
    def test_sd54_family_filtered_to_active_roster(self, district_output):
        """The withdrawn student's contact must not ship (zero-orphan invariant)."""
        _, out, _ = district_output
        family = _read_output(out, "Family")
        assert set(family["Student User ID"]) == {"S001"}

    @pytest.mark.parametrize("district_output", ["sd54myedbc"], indirect=True)
    def test_sd54_att_bookkeeping_sections_excluded(self, district_output):
        """SD54's schedule has no plain 'Course Code' column — exclusion must
        work via 'District Course Code'."""
        _, out, _ = district_output
        _assert_mt_excluded(out, "MT900")

    # ---- SD60: row_filters + learn60 emails + home-school rostering + collapse ----

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_family_row_filter_keeps_guardians_only(self, district_output):
        _, out, _ = district_output
        family = _read_output(out, "Family")
        assert set(family["Email"]) == {"john@mail.com"}, "non-guardian (N) contact must be dropped"
        assert len(family) == 1

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_generated_learn60_emails_sanitized_with_admission_yy(self, district_output):
        """firstlast + 2-digit admission year @learn60.ca; sanitize strips the
        apostrophe/hyphen from Mary-Jane O'Brien."""
        _, out, _ = district_output
        students = _read_output(out, "Students")
        emails = dict(zip(students["User ID"], students["Email Address"]))
        assert emails == {
            "S001": "alicesmith15@learn60.ca",
            "S002": "bobjones14@learn60.ca",
            "S003": "maryjaneobrien16@learn60.ca",
        }

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_cross_enrollment_collapses_to_one_row_keeping_both_schools(self, district_output):
        """S002 is Active at schools 200 AND 300: ONE Students row (home school),
        but enrollments preserved at BOTH schools."""
        _, out, _ = district_output
        students = _read_output(out, "Students")
        s002 = students[students["User ID"] == "S002"]
        assert len(s002) == 1
        assert s002["SchoolCode"].iloc[0] == "200"
        enrollments = _read_output(out, "Enrollments")
        s002_classes = set(enrollments[enrollments["User ID"] == "S002"]["Class ID"])
        assert any(cid.startswith("MT002_") for cid in s002_classes), "home-school class lost"
        assert any(cid.startswith("MT202_") for cid in s002_classes), "cross-school class lost"

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_rosters_under_home_school_number(self, district_output):
        """S003 attends school 210 but the Home school number is 200 —
        SchoolCode must be the home school."""
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert students[students["User ID"] == "S003"]["SchoolCode"].iloc[0] == "200"

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_active_no_primary_dropped(self, district_output):
        _, out, _ = district_output
        assert "S005" not in set(_read_output(out, "Students")["User ID"])

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_att_bookkeeping_sections_excluded(self, district_output):
        _, out, _ = district_output
        _assert_mt_excluded(out, "MT900")

    @pytest.mark.parametrize("district_output", ["sd60myedbc"], indirect=True)
    def test_sd60_class_name_without_primary_teacher_flag(self, district_output):
        """SD60's schedule has no Primary-Teacher flag; class names still carry
        the teacher name, the course-info Title, AND the section letter.

        The section letter comes from SD60's configured "section letter":
        "Section" column (the schedule has no "Section Letter") — pinned
        exactly since the spaced-key Name config drives naming.
        """
        _, out, _ = district_output
        classes = _read_output(out, "Classes")
        name = classes[classes["Class ID"].astype(str).str.startswith("MT002_")]["Name"].iloc[0]
        assert name == "Liu Math 10 (A) 2026", name

    # ---- SD45: Class IDs keep the START year of the school year ----

    @pytest.mark.parametrize("district_output", ["sd45myedbc", "sd48myedbc"], indirect=True)
    def test_class_id_year_suffix_follows_the_config(self, district_output):
        """sd45myedbc sets `class_id_year: start`, so every Class ID ends in the
        year its Start Date falls in (2026-27 -> _2026); sd48myedbc, on the
        default, ends in the End Date's year. Relational rather than a literal
        year: SD45's school year comes from today's date, so a pinned value
        would rot. Enrollments must agree with Classes on every ID."""
        sis, out, _ = district_output
        classes = _read_output(out, "Classes")
        column = "Start Date" if sis == "sd45myedbc" else "End Date"
        expected = classes[column].astype(str).str[:4]
        suffix = classes["Class ID"].astype(str).str.rsplit("_", n=1).str[-1]
        assert not classes.empty
        assert (suffix == expected).all(), classes[["Class ID", column]].to_string()
        enrolled = set(_read_output(out, "Enrollments")["Class ID"].astype(str))
        assert enrolled <= set(classes["Class ID"].astype(str))

    # ---- SD75: generated learn75.ca emails REPLACING the demographic column ----

    @pytest.mark.parametrize("district_output", ["sd75myedbc"], indirect=True)
    def test_sd75_generated_learn75_emails_replace_the_demographic_column(self, district_output):
        """MyEd BC holds non-district addresses for some Mission students, so the
        `Student email address` column is overridden by a generated one.

        Asserted as a dict against the User ID, not a set: the point is that
        EVERY row is re-keyed to the district domain. The fixture's demographic
        column carries `alice@test.ca` / `bob@test.ca` / `charlie@test.ca`, so a
        template that silently fell back to the source column would fail here.
        """
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert dict(zip(students["User ID"], students["Email Address"])) == {
            "S001": "s001@learn75.ca",
            "S002": "s002@learn75.ca",
            "S003": "s003@learn75.ca",
        }

    # ---- SD38: renamed email column + cross-enrollment collapse (mbp_core) ----

    @pytest.mark.parametrize("district_output", ["sd38myedbc"], indirect=True)
    def test_sd38_email_sourced_from_student_email_not_the_base_default(self, district_output):
        """SD38's real export names this column `Student Email`, not the base
        default `Student email address` — confirmed against a real GDE drop
        (see config/mappings/sd38myedbc_mapping.yaml). The fixture carries
        ONLY `Student Email`, so a config that regressed to the base default
        would ship every row blank here rather than pass by accident."""
        _, out, _ = district_output
        students = _read_output(out, "Students")
        assert dict(zip(students["User ID"], students["Email Address"])) == {
            "S002": "bob@test.ca",
            "S003": "charlie@test.ca",
        }

    @pytest.mark.parametrize("district_output", ["sd38myedbc"], indirect=True)
    def test_sd38_grade_7_to_12_scope_drops_grade_3(self, district_output):
        _, out, _ = district_output
        user_ids = set(_read_output(out, "Students")["User ID"])
        assert "S001" not in user_ids, "grade-3 S001 is outside the 7-12 scope"
        assert {"S002", "S003"} == user_ids

    # ---- SD75: homeroom split one grade lower than the base (K-6 / 7-12) ----

    @pytest.mark.parametrize("district_output", ["sd75myedbc"], indirect=True)
    def test_sd75_grade_6_gets_a_homeroom_and_grade_7_gets_scheduled_classes(self, district_output):
        """The split itself, asserted from BOTH sides of the line.

        A homeroom grade gets a homeroom class INSTEAD of subject ones, so the two
        halves are not independent — checking only that grade 7 gained a timetable
        class would still pass if grade 6 had lost its homeroom too. `_create_sd75_inputs`
        exists precisely so this boundary has a population to be asserted against.
        """
        _, out, _ = district_output
        classes = _read_output(out, "Classes")
        enrollments = _read_output(out, "Enrollments")
        by_class = dict(zip(classes["Class ID"].astype(str), classes["Name"].astype(str)))

        def class_ids_for(student: str) -> set[str]:
            rows = enrollments[enrollments["User ID"].astype(str) == student]
            return set(rows["Class ID"].astype(str))

        grade_6, grade_7 = class_ids_for("S001"), class_ids_for("S002")

        assert grade_6 == {"100_A1_2026"}, f"grade 6 should hold ONLY its homeroom: {sorted(grade_6)}"
        assert grade_7, "grade 7 was rostered into nothing at all"
        assert not [cid for cid in grade_7 if cid.endswith("_A1_2026")], (
            f"grade 7 still has a homeroom class: {sorted(grade_7)}"
        )
        assert all(cid.startswith("MT") for cid in grade_7), (
            f"grade 7 should hold timetable classes: {sorted(by_class.get(c, c) for c in grade_7)}"
        )

    # ---- SD83: class_rostering_grades: "homeroom" (K-8 SpacesEDU, 9-12 mbp+) ----

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_classes_are_EXACTLY_the_homeroom_grade_classes(self, district_output):
        """`class_rostering_grades: "homeroom"` rosters ONLY the homeroom grades.

        The fixture population is grades 3 / 10 / 12 at schools 100 / 200, so the
        one rostered class is S001's grade-3 homeroom. Asserted as SET EQUALITY,
        not a count: a subject class re-appearing under a different ID must fail.
        """
        _, out, _ = district_output
        class_ids = set(_read_output(out, "Classes")["Class ID"].dropna().astype(str))
        assert class_ids == {"100_A1_2026"}, sorted(class_ids)

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_has_no_subject_or_blended_classes(self, district_output):
        """Stated separately from the set equality above so a failure names the
        cause. MT002 (grade 10) and MT003 (grade 12) are the sections that would
        otherwise be rostered."""
        _, out, _ = district_output
        for entity in ("Classes", "Enrollments"):
            ids = set(_read_output(out, entity)["Class ID"].dropna().astype(str))
            assert not [cid for cid in ids if cid.startswith("MT")], f"{entity}: {sorted(ids)}"
            assert not [cid for cid in ids if cid.startswith("BLENDED_")], f"{entity}: {sorted(ids)}"

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_enrollments_reference_only_the_homeroom_class(self, district_output):
        """Two-sided pairing: Enrollments is NON-EMPTY and every Class ID it
        carries exists in Classes (`enrolled ⊆ classes` alone is satisfiable by
        emptiness, which is why the non-empty half is asserted with it)."""
        _, out, _ = district_output
        classes = set(_read_output(out, "Classes")["Class ID"].dropna().astype(str))
        enrollments = _read_output(out, "Enrollments")
        assert not enrollments.empty, "the homeroom enrollments themselves vanished"
        assert set(enrollments["Class ID"].dropna().astype(str)) <= classes

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_students_and_transcripts_are_UNCHANGED_by_the_class_scope(self, district_output):
        """The non-goal, proven: grades 9-12 stay on the roster (with no class
        enrollments) precisely so their myBlueprint+ transcripts still work."""
        _, out, _ = district_output
        assert set(_read_output(out, "Students")["User ID"]) == {"S001", "S002", "S003"}
        transcripts = _read_output(out, "StudentCourses")
        assert not transcripts.empty
        assert {"S002", "S003"} <= set(transcripts["Student ID"])

    # ---- SD83: Prefix-stated staff roles + active-staff filter (2026-09-14) ----

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_staff_roles_come_from_prefix_not_the_teaching_flag(self, district_output):
        """T004's Prefix says Administrator while its `Teaching Staff` flag says "Y".

        The base mapping's `map_role` would call it a teacher, so this row alone
        distinguishes the shipped config from the inherited one. Asserted as the
        full id→role mapping rather than a spot check, so a role flipping anywhere
        in the file fails here.
        """
        _, out, _ = district_output
        staff = _read_output(out, "Staff")
        assert dict(zip(staff["User ID"].astype(str), staff["Role"])) == {
            "T001": "teacher",
            "T003": "teacher",
            "T004": "administrator",
        }

    @pytest.mark.parametrize("district_output", ["sd83myedbc"], indirect=True)
    def test_sd83_excludes_non_role_prefixes_and_inactive_staff(self, district_output):
        """The two rows the fixture carries ONLY to be excluded, by the TWO different
        mechanisms that narrow this file — stated together because SD83 is the one
        district where both are in play, and separately from the role mapping above
        so a failure names which one stopped working.

        T900 is currently employed but holds a courtesy title in `Prefix`, so SD83's
        own `row_filters` drops it. The departed teacher holds a perfectly valid
        role and is dropped by `filter_departed_staff`, which SD83's config says
        nothing about — so this also asserts the universal rule still runs on a
        district that adds its own filter.

        `Role` is asserted non-empty because "excluded" must not be reachable by
        shipping the row with a blank role instead.
        """
        _, out, _ = district_output
        staff = _read_output(out, "Staff")
        ids = set(staff["User ID"].astype(str))
        assert "T900" not in ids, "a courtesy title in Prefix was published as a role"
        assert _DEPARTED_TEACHER_ID not in ids, "a departed staff member was published"
        assert staff["Role"].notna().all() and (staff["Role"].astype(str).str.strip() != "").all()

    # The sd83-only orphan-pairing test moved UP to
    # `test_teacher_enrollments_reference_published_staff`, which runs for every
    # emitting district — sd83 was the one config that does not use `map_role`,
    # so it exercised none of the mechanism that decides which staff ship.


# ---------------------------------------------------------------------------
# The Unity plain contact report — the plan 0053 S4 incident, pinned end to end
# ---------------------------------------------------------------------------

#: The entities Unity's config builds that do NOT depend on the contacts file.
_UNITY_REST = ("Students", "Staff", "Classes", "Enrollments", "StudentAttendance")

#: A user-dir overlay reproducing the owner's 2026-09-23 workaround: Unity with Family off.
_UNITY_WITHOUT_FAMILY_SIS = "unitynofamilytest"
_UNITY_WITHOUT_FAMILY_YAML = """_base: unitychristianmyedbc
global_config:
  enabled_entities:
    - Students
    - Staff
    - Classes
    - Enrollments
    - StudentAttendance
"""


def _run_unity_cli(input_dir: Path, output_dir: Path, monkeypatch: pytest.MonkeyPatch, sis: str) -> tuple[int, list]:
    """Run the REAL command line with ``--sftp`` over ``input_dir``; return (exit code, manifests)."""
    from src.main import cli

    manifests: list[list[str]] = []

    def _capture(*_args, manifest, **_kwargs) -> bool:
        manifests.append(list(manifest))
        return True

    monkeypatch.setattr("src.etl.pipeline._sftp_upload", _capture)
    code = cli(["--sis", sis, "--input", str(input_dir), "--output", str(output_dir), "--sftp"])
    return code, manifests


def _every_output_byte(output_dir: Path) -> bytes:
    """Every file the run left under ``output_dir``, archives included, concatenated."""
    return b"".join(p.read_bytes() for p in sorted(output_dir.rglob("*")) if p.is_file())


@pytest.mark.integration
class TestUnityAttendance:
    """Unity Christian's attendance (2026-10-30), end to end on the CLI over :func:`_write_unity_absences`.

    The daily file's echoed header row is dropped, its codes read under the base's injected names
    (no SD60-style override), and its grade 8+ day carries four rows.
    """

    def test_rows_follow_grade_and_the_echoed_header_is_not_a_record(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        input_dir, out = tmp_path / "in", tmp_path / "out"
        input_dir.mkdir()
        out.mkdir()
        _create_unitychristian_inputs(input_dir)
        code, manifests = _run_unity_cli(input_dir, out, monkeypatch, "unitychristianmyedbc")
        assert code == 0
        assert "StudentAttendance.csv" in manifests[0]
        attendance = _read_output(out, "StudentAttendance")
        counts = attendance["Student Number"].value_counts().to_dict()
        # S001 KF: full day 2 + tardy 1; S002 grade 08: full day 4 (its period row suppressed);
        # S003 grade 12: half day 2; S004: two period rows passed through.
        assert counts == {"S001": 3, "S002": 4, "S003": 2, "S004": 2}
        assert "Student Number" not in set(attendance["Student Number"]), "the echoed header shipped as a row"
        assert set(attendance.loc[attendance["Student Number"] == "S002", "Absence Category"]) == {"A-E"}
        assert set(attendance.loc[attendance["Student Number"] == "S004", "Absence Category"]) == {"A", "E AUTH"}
        assert set(attendance["Absence Date"]) == {"2026-10-01", "2026-10-02", "2026-10-03"}


@pytest.mark.integration
class TestUnityPlainContactReport:
    """Plan 0053 S4 — the Unity Christian 2026-09-22 incident, end to end on the CLI.

    The plain contact report cannot say who is a guardian, so Family's ``row_filters``
    raises (correctly: shipping every contact would send non-guardian PII). Family is
    ISOLATABLE, so the run COMPLETES without it: every other file is built, written and
    delivered exactly as it would be with Family switched off, and the record says the run
    was PARTIAL. Before S4 the whole run failed (exit 1) and nothing was delivered.
    """

    _SIS = "unitychristianmyedbc"

    @pytest.fixture()
    def plain(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        input_dir, output_dir = tmp_path / "in", tmp_path / "out"
        input_dir.mkdir()
        output_dir.mkdir()
        _create_unitychristian_plain_report_inputs(input_dir)
        code, manifests = _run_unity_cli(input_dir, output_dir, monkeypatch, self._SIS)
        return code, manifests, input_dir, output_dir

    def test_the_run_completes_exit_0_and_delivers_everything_but_family(self, plain):
        code, manifests, _input_dir, out = plain
        assert code == 0
        assert sorted(p.name for p in _entity_csvs(out)) == sorted(f"{e}.csv" for e in _UNITY_REST)
        assert not output_layout.csv_path(out, "Family.csv").exists()
        (zip_path,) = output_layout.acsv_zips(out)
        rostering = {f"{e}.csv" for e in _UNITY_REST if not output_layout.is_standalone(f"{e}.csv")}
        assert output_layout.zip_member_names(zip_path) == rostering
        assert len(manifests) == 1 and sorted(manifests[0]) == sorted(f"{e}.csv" for e in _UNITY_REST)

    def test_the_record_is_a_success_with_family_failed(self, plain):
        from src.history.store import read_run_records
        from src.ui_flet.home_status import LatestReason, build_record_for, classify_latest_reason

        records = read_run_records()
        assert records is not None and len(records) == 1
        record = records[0]
        assert record["status"] == "success" and record["error_category"] == "none"
        # Plan 0053 S6: the FAILED entry also names the two mapped columns the plain report lacks
        # (config spelling); kind and reason are the bulkhead's, unchanged. Plan 0053 S7: its labels
        # are the RAISING error's column only (the guardian filter), never the observation's whole
        # list, plus Family's one configured source file.
        assert record["entity_outcomes"]["Family"] == {
            "kind": "failed",
            "reason": "missing_source_column",
            "rows": 0,
            "missing_mapped": ["Email Address", "Parent Auth / Guardian"],
            "labels": ["Parent Auth / Guardian"],
            "file_label": "EmergencyContactInformation.txt",
        }
        for entity in _UNITY_REST:
            assert record["entity_outcomes"][entity]["kind"] == "built"
        assert classify_latest_reason(record, prior_build=build_record_for(records, 0)) is LatestReason.PARTIAL

    def test_the_planted_non_guardian_reaches_no_output_file(self, plain):
        _code, manifests, input_dir, out = plain
        marker = _PLAIN_REPORT_MARKER.encode("utf-8")
        # Non-vacuity: the marker IS in the input the run read.
        assert marker in (input_dir / "EmergencyContactInformation.txt").read_bytes()
        assert marker not in _every_output_byte(out)
        assert all(_PLAIN_REPORT_MARKER not in name for name in manifests[0])

    def test_the_planted_non_guardian_reaches_no_log_line(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
    ):
        """Since S4 the ``ENTITY NOT BUILT`` line carries Family's whole traceback
        (``exc_info=True``) — a log surface the old ``Pipeline failed:`` line never had. No
        record, message or formatted traceback (chained causes included) may carry the
        planted non-guardian."""
        import logging
        import logging.config

        input_dir, out = tmp_path / "in", tmp_path / "out"
        input_dir.mkdir()
        out.mkdir()
        _create_unitychristian_plain_report_inputs(input_dir)
        # The CLI's ``fileConfig`` REPLACES the root logger's handlers (caplog's included), so
        # re-attach caplog after it runs — at DEBUG, wider than the real INFO sink.
        real_file_config = logging.config.fileConfig

        def _file_config_keeping_caplog(*args, **kwargs):  # noqa: ANN202
            real_file_config(*args, **kwargs)
            logging.getLogger().addHandler(caplog.handler)
            logging.getLogger().setLevel(logging.DEBUG)

        monkeypatch.setattr(logging.config, "fileConfig", _file_config_keeping_caplog)
        try:
            with caplog.at_level(logging.DEBUG):
                code, _manifests = _run_unity_cli(input_dir, out, monkeypatch, self._SIS)
        finally:
            logging.getLogger().removeHandler(caplog.handler)
        assert code == 0
        formatter = logging.Formatter()
        texts = [
            record.getMessage() + ("\n" + formatter.formatException(record.exc_info) if record.exc_info else "")
            for record in caplog.records
        ]
        # Non-vacuity: the traceback-carrying line this test exists for WAS captured, once.
        not_built = [
            record
            for record in caplog.records
            if record.getMessage().startswith("ENTITY NOT BUILT [Family]") and record.exc_info is not None
        ]
        assert len(not_built) == 1, "the Family traceback line was not captured — the sweep below would be vacuous"
        leaked = [text for text in texts if _PLAIN_REPORT_MARKER in text]
        assert not leaked, f"{len(leaked)} log record(s) carried the planted non-guardian"
        # …and the REAL sink, the district's etl_tool.log, holds the same traceback and no marker.
        from src.utils.paths import user_log_file

        log_text = user_log_file().read_text(encoding="utf-8")
        assert "ENTITY NOT BUILT [Family]" in log_text and "Traceback" in log_text
        assert _PLAIN_REPORT_MARKER not in log_text

    def test_the_other_four_files_are_byte_identical_to_a_run_with_family_switched_off(
        self, plain, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """What the owner did by hand on 2026-09-23 (an overlay with Family removed from
        ``enabled_entities``) is exactly what the bulkhead now does automatically."""
        from src.utils.paths import ensure_user_mappings_dir

        _code, _manifests, input_dir, out = plain
        (ensure_user_mappings_dir() / f"{_UNITY_WITHOUT_FAMILY_SIS}_mapping.yaml").write_text(
            _UNITY_WITHOUT_FAMILY_YAML, encoding="utf-8"
        )
        switched_off = tmp_path / "out_without_family"
        switched_off.mkdir()
        code, _ = _run_unity_cli(input_dir, switched_off, monkeypatch, _UNITY_WITHOUT_FAMILY_SIS)
        assert code == 0
        assert sorted(p.name for p in _entity_csvs(switched_off)) == sorted(f"{e}.csv" for e in _UNITY_REST)
        for entity in _UNITY_REST:
            assert (
                output_layout.csv_path(out, f"{entity}.csv").read_bytes()
                == output_layout.csv_path(switched_off, f"{entity}.csv").read_bytes()
            ), entity

    def test_the_twin_the_enhanced_report_builds_family_with_guardians_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        from src.history.store import read_run_records
        from src.ui_flet.home_status import LatestReason, build_record_for, classify_latest_reason

        input_dir, out = tmp_path / "in", tmp_path / "out"
        input_dir.mkdir()
        out.mkdir()
        _create_unitychristian_inputs(input_dir)
        code, manifests = _run_unity_cli(input_dir, out, monkeypatch, self._SIS)
        assert code == 0
        assert "Family.csv" in manifests[0]
        shipped = set(_read_output(out, "Family")["Email"].dropna().astype(str))
        assert _GUARDIAN_CONTACT_EMAIL in shipped and _NON_GUARDIAN_CONTACT_EMAIL not in shipped
        records = read_run_records()
        assert records is not None
        assert {entry["kind"] for entry in records[0]["entity_outcomes"].values()} == {"built"}
        assert classify_latest_reason(records[0], prior_build=build_record_for(records, 0)) is LatestReason.CLEAN
