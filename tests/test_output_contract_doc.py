"""The drift gate between the published output contract and its in-test mirror.

``docs/developer/output-contract.md`` is the MAINTAINED authority for what
DistrictSync emits; ``tests/contract_schema.py`` is the machine-readable mirror
the suite enforces. Both are hand-maintained — there is no generator — so this
module is what stops them diverging silently. Without it, the doc could say one
thing while every test happily enforced another, which is the worst possible
failure for a document whose whole value is being trustworthy.

Three tables in the doc are machine-read, each behind an explicit
``<!-- contract-table: <id> -->`` anchor so parsing is exact rather than
heuristic (a heading rename can't silently detach a table from its gate):

* ``<!-- contract-table: <Entity> -->`` (one per entity) — the ``Column`` cells,
  IN ORDER, must equal ``OUTPUT_SCHEMA[entity]``. Both directions are closed: an
  entity in the schema with no anchored table fails, and an anchored table for an
  entity absent from the schema fails.
* ``<!-- contract-table: bom-matrix -->`` — the per-entity encoding must agree
  with ``NO_BOM_ENTITIES`` (which ``test_contract`` separately ties to
  ``DataLoader.csv_encoding``, the code SSOT — so doc, contract data and writer
  are pinned in one chain).
* ``<!-- contract-table: expected-outputs -->`` — the "CSVs the contract sweep
  asserts" column must equal ``EXPECTED_ENTITIES``, and the "Entities enabled"
  column must equal each config's real ``active_entities()``.

A failure here means the doc and the enforced contract disagree. Fix whichever is
wrong — but note that changing the ENFORCED side is a partner-visible contract
change and hits the re-confirmation trigger named in the doc's Trust chain.

This module is deliberately free of pipeline fixtures: it reads a file and a
constants module, nothing else.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.config.loader import load_config
from src.etl.required_fields import REQUIRED_OUTPUT_FIELDS
from tests.contract_schema import EXPECTED_ENTITIES, NO_BOM_ENTITIES, ORDER_AUTHORITY, OUTPUT_SCHEMA

DOC_PATH = Path(__file__).resolve().parents[1] / ORDER_AUTHORITY

_ANCHOR_RE = re.compile(r"<!--\s*contract-table:\s*(?P<id>[A-Za-z0-9_-]+)\s*-->")

#: The machine-readable Q5 status line plan 0053 S4's FAQ parity test reads (``answered`` since
#: 2026-09-30 — the old S14, folded into S13d). Exactly one, on a line of its own, with a closed value set.
_Q5_STATUS_RE = re.compile(r"^Q5-status: (?P<status>\S+)$", re.MULTILINE)
_Q5_STATUSES = frozenset({"open", "answered"})


def _doc_text() -> str:
    assert DOC_PATH.is_file(), (
        f"The output contract doc is missing at {DOC_PATH}. It is the authority this suite mirrors "
        f"({ORDER_AUTHORITY}); deleting it does not relax the contract, it removes its provenance."
    )
    return DOC_PATH.read_text(encoding="utf-8")


def _clean_cell(cell: str) -> str:
    """Strip markdown emphasis/code fences so a bolded cell reads as its value."""
    return cell.replace("**", "").replace("`", "").strip()


def _table_after(text: str, anchor_id: str) -> list[dict[str, str]]:
    """Return the first markdown table following ``<!-- contract-table: id -->``.

    Rows come back as header->cell dicts with markdown emphasis stripped. A row
    whose cell count disagrees with the header fails loud rather than silently
    mis-aligning columns (a mis-aligned parse would compare the wrong cells and
    could green a real drift).
    """
    match = _ANCHOR_RE.search(text, 0)
    while match is not None and match.group("id") != anchor_id:
        match = _ANCHOR_RE.search(text, match.end())
    assert match is not None, (
        f"No '<!-- contract-table: {anchor_id} -->' anchor in {ORDER_AUTHORITY}. "
        f"The anchor is what binds that table to this gate — removing it disables the check."
    )

    lines = text[match.end() :].splitlines()
    block: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|"):
            block.append(stripped)
        elif block:
            break  # table ended
        # else: blank/prose between the anchor and its table — keep looking
    assert len(block) >= 3, f"Anchor '{anchor_id}' in {ORDER_AUTHORITY} is not followed by a markdown table."

    def cells(row: str) -> list[str]:
        return [_clean_cell(c) for c in row.strip().strip("|").split("|")]

    header = cells(block[0])
    rows: list[dict[str, str]] = []
    for raw in block[2:]:  # block[1] is the |---|---| separator
        values = cells(raw)
        assert len(values) == len(header), (
            f"Table '{anchor_id}' in {ORDER_AUTHORITY} has a row with {len(values)} cells but "
            f"{len(header)} headers: {raw}"
        )
        rows.append(dict(zip(header, values)))
    return rows


def _anchored_ids(text: str) -> set[str]:
    return {m.group("id") for m in _ANCHOR_RE.finditer(text)}


def _ordered_anchor_ids(text: str) -> list[str]:
    """Anchor ids in DOCUMENT order, duplicates included."""
    return [m.group("id") for m in _ANCHOR_RE.finditer(text)]


#: Every anchored table, in the order the document must present them: the BOM
#: matrix, then the 8 entities in EMITTED order (the base myedbc `mappings` key
#: order), then the per-config expected-outputs table.
EXPECTED_ANCHOR_ORDER = [
    "bom-matrix",
    "Students",
    "Staff",
    "Family",
    "Classes",
    "Enrollments",
    "CourseInfo",
    "StudentCourses",
    "StudentAttendance",
    "expected-outputs",
]


def _split_entities(cell: str) -> set[str]:
    return {part.strip() for part in cell.split(",") if part.strip()}


# ---------------------------------------------------------------------------
# Per-entity column tables
# ---------------------------------------------------------------------------


def test_doc_documents_exactly_the_contract_entities():
    """Every entity in the contract has a documented column table, and vice versa.

    Closes both directions: an entity added to ``OUTPUT_SCHEMA`` without a doc
    section would ship undocumented, and a doc section for an entity we no longer
    emit would mislead the partner.
    """
    documented = _anchored_ids(_doc_text()) - {"expected-outputs", "bom-matrix"}
    assert documented == set(OUTPUT_SCHEMA), (
        f"{ORDER_AUTHORITY} documents entities {sorted(documented)}, the contract has "
        f"{sorted(OUTPUT_SCHEMA)} (undocumented: {sorted(set(OUTPUT_SCHEMA) - documented) or 'none'}; "
        f"documented but not emitted: {sorted(documented - set(OUTPUT_SCHEMA)) or 'none'})"
    )


def test_anchors_are_unique_and_in_the_documented_section_order():
    """The anchor list, in document order, is exactly ``EXPECTED_ANCHOR_ORDER``.

    ONE assertion closing two holes at once:

    * **Duplicates** — ``_table_after`` takes the FIRST matching anchor, so a
      second ``<!-- contract-table: Students -->`` (an easy copy-paste) would
      leave a whole table completely ungated while everything stayed green.
    * **Section order** — the doc claims its entities are "in emitted order".
      Nothing else checks that claim: the per-entity tests are parametrized by
      entity, so reordering the doc's SECTIONS could not turn any of them red.
    """
    actual = _ordered_anchor_ids(_doc_text())
    assert actual == EXPECTED_ANCHOR_ORDER, (
        f"{ORDER_AUTHORITY} anchor ids in document order are {actual}, expected "
        f"{EXPECTED_ANCHOR_ORDER}. A DUPLICATE id silently un-gates a table (the parser takes "
        f"the first match); a reordering breaks the doc's own 'in emitted order' claim."
    )


@pytest.mark.parametrize("entity", sorted(OUTPUT_SCHEMA))
def test_doc_column_table_matches_the_contract_in_order(entity):
    """The doc's per-entity column table equals ``OUTPUT_SCHEMA[entity]``, IN ORDER.

    Order is the point: emitted columns are positional, so a doc that lists the
    right columns in the wrong order documents a file we do not produce.
    """
    rows = _table_after(_doc_text(), entity)
    documented = [row["Column"] for row in rows]
    assert documented == OUTPUT_SCHEMA[entity], (
        f"{ORDER_AUTHORITY} -> '{entity}' column table has drifted from the enforced contract.\n"
        f"  doc:      {documented}\n"
        f"  contract: {OUTPUT_SCHEMA[entity]}\n"
        f"  Fix whichever is wrong — but changing the CONTRACT side is a partner-visible change "
        f"requiring importer re-confirmation (see the doc's Trust chain), not a test edit."
    )


def test_doc_column_tables_number_their_rows_consistently():
    """The doc's '#' column is 1..N — a hand-written table's cheapest self-check.

    Catches a duplicated or dropped row that happens to leave the column NAMES in
    a valid order (e.g. a copy-paste that repeats a row and shifts every number).
    """
    text = _doc_text()
    for entity in sorted(OUTPUT_SCHEMA):
        numbers = [row["#"] for row in _table_after(text, entity)]
        expected = [str(i) for i in range(1, len(OUTPUT_SCHEMA[entity]) + 1)]
        assert numbers == expected, f"{ORDER_AUTHORITY} -> '{entity}' rows are numbered {numbers}, expected {expected}"


def _required_column_mismatches(text: str) -> list[str]:
    """Every way the per-entity tables' ``Required`` column disagrees with the code's table.

    Plan 0053 S13d: ``src/etl/required_fields.REQUIRED_OUTPUT_FIELDS`` is the ONE declaration of
    the values SpacesEDU's import requires; a rostering table must mark exactly those columns
    ``Required`` and every other ``Optional``, and a course/attendance table (outside the spec the
    code mirrors) must carry no ``Required`` column at all. Empty = the doc and the code agree.
    """
    problems: list[str] = []
    for entity in sorted(OUTPUT_SCHEMA):
        rows = _table_after(text, entity)
        carries = bool(rows) and "Required" in rows[0]
        if entity not in REQUIRED_OUTPUT_FIELDS:
            if carries:
                problems.append(
                    f"{entity}: carries a Required column, but the spec's required values cover the rostering files only"
                )
            continue
        if not carries:
            problems.append(f"{entity}: no Required column")
            continue
        marked = [row["Column"] for row in rows if row["Required"] == "Required"]
        if sorted(marked) != sorted(REQUIRED_OUTPUT_FIELDS[entity]):
            problems.append(
                f"{entity}: marks {sorted(marked)} Required, the code requires {sorted(REQUIRED_OUTPUT_FIELDS[entity])}"
            )
        problems += [
            f"{entity}.{row['Column']}: Required cell is {row['Required']!r}, not 'Required' or 'Optional'"
            for row in rows
            if row["Required"] not in ("Required", "Optional")
        ]
    return problems


class TestTheRequiredColumnIsTheCodesTable:
    """``output-contract.md`` marks every rostering column Required / Optional (plan 0053 S13d) —
    pinned both ways to ``required_fields.REQUIRED_OUTPUT_FIELDS``, with doctored twins."""

    def test_the_doc_marks_exactly_the_codes_required_values(self):
        assert _required_column_mismatches(_doc_text()) == []

    def test_non_vacuity_every_rostering_table_carries_the_column_and_both_values(self):
        text = _doc_text()
        values = {row["Required"] for entity in REQUIRED_OUTPUT_FIELDS for row in _table_after(text, entity)}
        assert values == {"Required", "Optional"}
        assert sum(len(fields) for fields in REQUIRED_OUTPUT_FIELDS.values()) >= 20

    def test_doctored_a_required_column_marked_optional_is_red(self):
        text = _doc_text()
        doctored = text.replace("| 4 | Email | Required |", "| 4 | Email | Optional |", 1)
        assert doctored != text, "the doctoring must target a real row (Staff.Email)"
        assert _required_column_mismatches(doctored) == [
            "Staff: marks ['First Name', 'Last Name', 'Role', 'School ID', 'User ID'] Required, the code requires "
            "['Email', 'First Name', 'Last Name', 'Role', 'School ID', 'User ID']"
        ]

    def test_doctored_an_optional_column_marked_required_is_red(self):
        text = _doc_text()
        doctored = text.replace("| 9 | Homeroom | Optional |", "| 9 | Homeroom | Required |", 1)
        assert doctored != text, "the doctoring must target a real row (Students.Homeroom)"
        (problem,) = _required_column_mismatches(doctored)
        assert problem.startswith("Students: marks") and "'Homeroom'" in problem

    def test_doctored_a_required_column_on_a_course_feed_is_red(self):
        lines = _doc_text().splitlines()
        first = next(i for i, line in enumerate(lines) if line == "<!-- contract-table: CourseInfo -->")
        first = next(i for i in range(first, len(lines)) if lines[i].startswith("| #"))
        last = next(i for i in range(first, len(lines)) if not lines[i].startswith("|"))
        lines[first] += " Required |"
        lines[first + 1] += "---|"
        for i in range(first + 2, last):
            lines[i] += " Optional |"
        assert _required_column_mismatches("\n".join(lines)) == [
            "CourseInfo: carries a Required column, but the spec's required values cover the rostering files only"
        ]


def test_every_column_row_in_the_anchored_tables_carries_a_status_and_a_basis():
    """No verdict row may ship without provenance.

    SCOPE, stated honestly: this checks the rows **within the eight anchored
    per-entity tables**. Verdict-shaped rows elsewhere in the doc (the delivery
    envelope, the BOM matrix, the quoting table, the attendance knob table) are
    not parsed here — the anchored tables are the machine-read surface.

    The doc's premise is that a reader can tell a confirmed claim from an
    unconfirmed one. A blank Status or Basis cell silently reintroduces the
    doc-wide-stamp problem this format exists to prevent.
    """
    text = _doc_text()
    blanks: list[str] = []
    for entity in sorted(OUTPUT_SCHEMA):
        for row in _table_after(text, entity):
            if not row["Status"] or not row["Basis"]:
                blanks.append(f"{entity}.{row['Column']} (status={row['Status']!r}, basis={row['Basis']!r})")
    assert not blanks, f"{ORDER_AUTHORITY} has verdict rows missing Status or Basis: {blanks}"


def test_the_confirmed_stamp_appears_on_exactly_the_two_owner_confirmed_columns():
    """Confirmation is PER ROW. Only the two owner-confirmed columns may claim it.

    SCOPE: the eight anchored per-entity tables (a stamp in prose outside them is not
    seen; the doc-wide stamp count was retired in DSYNC-138).
    """
    text = _doc_text()
    confirmed: set[str] = set()
    for entity in sorted(OUTPUT_SCHEMA):
        for row in _table_after(text, entity):
            if row["Status"].startswith("confirmed"):
                confirmed.add(f"{entity}.{row['Column']}")
    assert confirmed == {"Students.EnrollStatus", "Students.SchoolCode"}, (
        f"Columns marked confirmed-against-the-live-importer are {sorted(confirmed)}; only "
        f"Students.EnrollStatus and Students.SchoolCode were confirmed (2026-07-27). "
        f"A new confirmation needs an owner check against the live importer, not a doc edit."
    )


def test_q5_carries_exactly_one_machine_readable_status_line():
    """``Q5-status: <open|answered>`` is a CONTRACT for plan 0053's FAQ parity test (S4).

    A second line would let the two disagree; a missing one would make that test read
    nothing and pass vacuously; a free-text value would make "answered" unrepresentable
    by the closed set S4 switches on.
    """
    statuses = [m.group("status") for m in _Q5_STATUS_RE.finditer(_doc_text())]
    assert len(statuses) == 1, (
        f"{ORDER_AUTHORITY} must carry exactly one `Q5-status:` line (found {len(statuses)}). "
        f"Plan 0053 S4's partner-FAQ parity test reads it to decide whether the FAQ's pending clause is due."
    )
    assert statuses[0] in _Q5_STATUSES, (
        f"`Q5-status: {statuses[0]}` is not one of {sorted(_Q5_STATUSES)} — `answered` means SpacesEDU's "
        f"answer is recorded, dated, beside each part of the question."
    )


# ---------------------------------------------------------------------------
# BOM matrix
# ---------------------------------------------------------------------------


def test_doc_bom_matrix_matches_the_contract():
    """The doc's BOM matrix agrees with ``NO_BOM_ENTITIES`` for every entity.

    ``test_contract.test_loader_encoding_policy_matches_the_contract`` ties
    ``NO_BOM_ENTITIES`` to ``DataLoader.csv_encoding`` (the code SSOT), so
    together the two tests pin doc -> contract data -> writer.
    """
    rows = _table_after(_doc_text(), "bom-matrix")
    documented: dict[str, str] = {}
    for row in rows:
        # Cells read "utf-8-sig (BOM)" / "utf-8 (NO BOM)" once emphasis and code
        # fences are stripped — the encoding is the first token, the rest is prose.
        tokens = row["Encoding"].split()
        assert tokens, f"{ORDER_AUTHORITY} -> BOM matrix row {row['Entity']!r} has an empty Encoding cell"
        documented[row["Entity"]] = tokens[0]

    expected = {entity: ("utf-8" if entity in NO_BOM_ENTITIES else "utf-8-sig") for entity in OUTPUT_SCHEMA}
    assert documented == expected, (
        f"{ORDER_AUTHORITY} -> BOM matrix disagrees with the contract.\n"
        f"  doc:      {documented}\n"
        f"  contract: {expected}\n"
        f"  The per-entity BOM rule is a named re-confirmation trigger — a change needs importer "
        f"confirmation before merge."
    )


# ---------------------------------------------------------------------------
# Expected-outputs table
# ---------------------------------------------------------------------------


def _expected_outputs_rows() -> dict[str, dict[str, str]]:
    rows = _table_after(_doc_text(), "expected-outputs")
    by_config = {row["Config"]: row for row in rows}
    assert len(by_config) == len(rows), f"{ORDER_AUTHORITY} -> expected-outputs table lists a config twice"
    return by_config


def test_expected_outputs_table_covers_every_bundled_config():
    """The doc's table and ``EXPECTED_ENTITIES`` cover exactly the same configs.

    A newly bundled config lands in the published doc by turning this red, never
    by being silently undocumented.
    """
    documented = set(_expected_outputs_rows())
    assert documented == set(EXPECTED_ENTITIES), (
        f"{ORDER_AUTHORITY} -> expected-outputs documents {sorted(documented)}, the contract table "
        f"covers {sorted(EXPECTED_ENTITIES)}"
    )


@pytest.mark.parametrize("sis", sorted(EXPECTED_ENTITIES))
def test_expected_outputs_table_matches_the_contract_table(sis):
    """The doc's asserted-CSVs cell equals ``EXPECTED_ENTITIES[sis]``.

    Compared as SETS: the cell's left-to-right order is presentation (files land
    in a folder, not a sequence), whereas COLUMN order within a file is contract
    and is pinned separately above.
    """
    cell = _expected_outputs_rows()[sis]["CSVs the contract sweep asserts"]
    documented = _split_entities(cell)
    assert documented == set(EXPECTED_ENTITIES[sis]), (
        f"{ORDER_AUTHORITY} -> expected-outputs['{sis}'] says {sorted(documented)}, the contract "
        f"table says {sorted(EXPECTED_ENTITIES[sis])}"
    )


@pytest.mark.parametrize("sis", sorted(EXPECTED_ENTITIES))
def test_expected_outputs_table_enabled_column_matches_the_real_config(sis):
    """The doc's 'Entities enabled' cell equals the config's real ``active_entities()``.

    This is the column that makes the sd51myedbc row honest — the config enables
    StudentAttendance while the contract sweep asserts only its four rostering
    CSVs (its fixture withholds the absence GDEs on purpose). Gating the two
    columns against two different sources is what keeps that distinction from
    collapsing into a comfortable half-truth.
    """
    cell = _expected_outputs_rows()[sis]["Entities enabled"]
    documented = _split_entities(cell)
    active = set(load_config(sis).active_entities())
    assert documented == active, (
        f"{ORDER_AUTHORITY} -> expected-outputs['{sis}'] enabled column says {sorted(documented)}, "
        f"the config enables {sorted(active)}"
    )


# ---------------------------------------------------------------------------
# Front matter <-> changelog (plan 0043)
# ---------------------------------------------------------------------------
_CONTRACT_VERSION_RE = re.compile(r"^\|\s*\*\*contract_version\*\*\s*\|\s*`(?P<version>[^`]+)`\s*\|\s*$", re.M)
_CHANGELOG_ROW_RE = re.compile(r"^\|\s*(?P<version>\d+\.\d+\.\d+)\s*\|\s*(?P<date>\d{4}-\d{2}-\d{2})\s*\|", re.M)


def _changelog_rows() -> list[tuple[str, str]]:
    return [(m.group("version"), m.group("date")) for m in _CHANGELOG_ROW_RE.finditer(_doc_text())]


def test_the_declared_contract_version_is_the_newest_changelog_row():
    """`contract_version`, `emitted_by` and the changelog had ZERO test references
    until plan 0043 — the one part of this document with a version discipline was
    the only part nothing checked.

    The failure this catches is specific and quiet: someone states a new fact in
    the tables, bumps the front-matter version, and forgets the changelog row (or
    the reverse). Either way a reader can no longer tell WHICH statement a version
    number refers to, which is the whole point of versioning the document.
    """
    declared = _CONTRACT_VERSION_RE.search(_doc_text())
    assert declared, f"{ORDER_AUTHORITY}: no `contract_version` front-matter row found"
    rows = _changelog_rows()
    assert rows, f"{ORDER_AUTHORITY}: the changelog table has no version rows"
    assert declared.group("version") == rows[0][0], (
        f"{ORDER_AUTHORITY}: front matter declares contract_version "
        f"{declared.group('version')!r} but the newest changelog row is {rows[0][0]!r} "
        f"({rows[0][1]}) — bump both or neither"
    )


def test_the_changelog_is_newest_first_and_carries_no_duplicate_version():
    """The positive twin: the row above is only meaningful if 'newest' really is
    the first row. Asserted on the DATES rather than on the version strings, so a
    mis-ordered pair cannot satisfy it by accident."""
    rows = _changelog_rows()
    dates = [date for _version, date in rows]
    assert dates == sorted(dates, reverse=True), f"{ORDER_AUTHORITY}: changelog rows are not newest-first: {dates}"
    versions = [version for version, _date in rows]
    assert len(set(versions)) == len(versions), f"{ORDER_AUTHORITY}: duplicate changelog version: {versions}"
