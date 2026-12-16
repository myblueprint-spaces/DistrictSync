# Testing

---

## Running tests

```bash
# All tests
python -m pytest tests/ -v

# With coverage (enforces 80% minimum)
python -m pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=80

# Single test file
python -m pytest tests/test_transform_students.py -v

# Single test by name
python -m pytest tests/ -k "test_active_only_filter" -v
```

---

## Test layout

| File | What it covers |
|------|----------------|
| `test_transform_students.py` | StudentTransformer — active filter, grade mapping, email generation |
| `test_transform_staff.py` | StaffTransformer — roster join, role mapping, deduplication |
| `test_transform_family.py` | FamilyTransformer — contact extraction, missing email handling |
| `test_transform_classes.py` | ClassTransformer — homeroom generation, subject class joins |
| `test_transform_enrollments.py` | EnrollmentTransformer — student + teacher enrollment rows |
| `test_blended_classes.py` | BlendedClassService — same teacher/time/grade detection |
| `test_grade_mapping.py` | `grade_to_ceds()` — all grade code variants |
| `test_email_generation.py` | `generate_student_email()` — format string substitution |
| `test_class_generation.py` | `generate_class_name()`, `generate_class_id()` |
| `test_enrollment_status.py` | Active/inactive/pre-reg status filtering |
| `test_role_mapping.py` | `map_role()` — Y → teacher, anything else → no role (never administrator) |
| `test_school_year.py` | `determine_school_year()` — data-derived and date-fallback |
| `test_source_config.py` | `normalize_source_config()` — dict/list/list-of-dict formats |
| `test_extractor.py` | DataExtractor — encoding fallback, delimiter detection |
| `test_loader.py` | DataLoader — transactional write, atomic commit, rollback on failure |
| `test_config.py` | YAML loading, Pydantic validation, inheritance, cycle detection |
| `test_registry.py` | Registry — correct transformer returned, DefaultTransformer fallback |
| `test_quality_report.py` | DataQualityReport — missing fields, duplicates, orphan detection |
| `test_cli.py` | CLI flags — `--dry-run`, `--diff`, `--quality`, transactional write |
| `test_benchmarks.py` | Performance benchmarks — excluded from CI, run manually |
| `test_schema_drift_matrix.py` | The schema-drift matrix — every bundled config × source file × dropped column through the whole pipeline; deselected by default, run by CI's own `drift-matrix` job (see below) |
| `test_golden_snapshots.py` | Golden output snapshots — every bundled config's emitted CSVs byte-compared with `tests/snapshots/golden/<config>/` (see below) |

---

## Conventions

### A test must be able to fail for the reason it claims

These rules are the lessons of earlier slices; each names a way a check went green while proving nothing.

- **Pair every absence assertion.** "X was not created / changed / logged" also passes when the mechanism never runs. Put a positive twin in the same suite that proves the same mechanism does create X (the `--dry-run` ↔ `write-run` `history.db` pair in `scripts/ci_flet_pack_smoke.py`).
- **Pin every copied literal.** A string copied out of `src/` into a script, CI file or doc rots into an assertion about text nothing produces. Tie it back with a parity test driven off one shared value, never a comment asking someone to keep two places in step.
- **A skip proves nothing.** When a precondition is missing, refuse once, up front, instead of skipping each check.
- **Prove a new assertion can fail.** Break what it guards, see it go red, restore. When an expected-values table must differ from the real values, list the gaps in a named constant checked both ways (`tests/contract_schema.py`'s `DELIBERATELY_UNCOVERED`). A test that collects constants by a filter (an `isinstance` sweep) states what its filter cannot see.
- **A structural pin names what it guards.** A source or AST pin lists every module it inspects in a named constant and reports counts per module. Prove it with a change that fails the assertion, not one that fails on import.
- **Pin a removed parameter structurally.** When a refactor's guarantee is that a parameter is gone, assert the function signature; behaviour tests stay green if it quietly comes back.
- **An artifact criterion needs the artifact.** A check that names the built exe or installer is not met by running the source another way. If it cannot be built here, report it as pending and name the CI run that decides it.
- **Isolate anything that edits source to test it.** An agent or script that mutates source to perturb a test works in its own worktree or copy, never a shared one.

### No file I/O in unit tests

Unit tests create DataFrames directly. They do not write or read `.txt` / `.csv` files. Use `tmp_path` (pytest built-in) only in integration / E2E tests.

```python
# Good
df = pd.DataFrame({"student number": ["1001"], "grade": ["10"]})
result = StudentTransformer().transform(df, mapping, context)

# Avoid in unit tests
df = pd.read_csv("tests/fixtures/students.txt")
```

### Fixtures in conftest.py

Shared fixtures (base mappings, standard DataFrames, a default `TransformContext`) live in `tests/conftest.py`. Import them by name in any test file without explicit imports — pytest discovers them automatically.

### School year mocking

`BaseTransformer.determine_school_year()` falls back to `datetime.now()` when no school year data is in the source files. Mock it in tests that need a deterministic year:

```python
from unittest.mock import patch

def test_school_year_fallback():
    with patch("src.etl.transformers.base.datetime") as mock_dt:
        mock_dt.now.return_value.year = 2025
        mock_dt.now.return_value.month = 9   # September → school year 2025
        year = BaseTransformer().determine_school_year({}, {})
    assert year == 2025
```

### TransformContext construction

```python
from src.etl.transformers.context import TransformContext

context = TransformContext(
    raw_data={"StudentSchedule.txt": schedule_df, "CourseInformation.txt": course_df},
    school_year=2025,
    academic_start="2025-08-25",
    academic_end="2026-07-25",
    students_output=None,   # set to a DataFrame if the entity under test needs it
)
```

### Testing config inheritance

```python
from src.config.loader import load_config
from pathlib import Path

def test_sd48_inherits_base(tmp_path):
    # Write minimal base config
    (tmp_path / "myedbc_mapping.yaml").write_text("...")
    (tmp_path / "sd48myedbc_mapping.yaml").write_text("_base: myedbc\n...")
    cfg = load_config("sd48myedbc", config_dir=tmp_path)
    assert cfg.sis == "MyEducationBC"
```

Always pass `config_dir=tmp_path` in config tests so they don't read from `config/mappings/`.

---

## Coverage configuration

`pyproject.toml` omits certain modules from coverage — logging config plus the
Flet view-glue modules (thin `flet`-touching views; their pure logic lives in
COUNTED helpers that carry the 80% gate):

```toml
[tool.coverage.run]
omit = [
    "src/utils/logger.py",   # logging configuration only
    "src/ui_flet/shell.py",  # view glue — pure logic tested in COUNTED helpers
    "src/ui_flet/launcher.py",
    # ... other src/ui_flet view-glue modules
]
```

---

## Benchmarks

`tests/test_benchmarks.py` uses `pytest-benchmark` with a 5,000-row synthetic dataset. These tests are excluded from CI via the `not benchmark` marker:

```toml
# pyproject.toml
[tool.pytest.ini_options]
addopts = "-v --tb=short -m 'not benchmark and not drift_matrix'"
```

Run manually when profiling:

```bash
python -m pytest tests/test_benchmarks.py -v --benchmark-only
```

## The schema-drift matrix

`tests/test_schema_drift_matrix.py` (plan 0053 S13b, `docs/developer/failure-policy.md` §5) drops every column of every headered source file each bundled config's contract fixture writes, one at a time, runs the whole pipeline, and checks the outcome the failure policy declares — derived from `source_files`, `outcomes.ENTITY_CRITICALITY`/`DEPENDS_ON` and the fail-closed guards the code itself calls (a spy on `columns.require_columns`), never from a per-column expectation list; after the full run it asserts every §5 `require-columns` row was raised by some case or is listed unreachable with its reason. About 1,000 runs (~3½ minutes locally), so the parametrised cases carry the `drift_matrix` marker, are deselected by the default `addopts` above, and run in CI's own `drift-matrix` job (ubuntu + windows). The module's derivation, checker, one real case per outcome class and its planted-regression twins stay in the default run. A new district's contract fixture joins the matrix automatically. Run it locally before landing anything that changes what a transformer reads:

```bash
python -m pytest tests/test_schema_drift_matrix.py -m drift_matrix -q -rx
```

A combination that contradicts the policy and awaits a decision is listed in the module's `KNOWN_FINDINGS` with its reason and where it is tracked, as a strict `xfail` that turns red the day it stops reproducing. The registry is empty today: the two findings the matrix first registered were owner-ruled on 2026-09-26 and fixed in the code.


## Golden output snapshots

`tests/test_golden_snapshots.py` (DSYNC-131) pins the output VALUES of every bundled config; `tests/test_contract.py` pins only their shape. Each config runs against the synthetic input its contract fixture builds (`test_contract._DISTRICT_SETUP`, reused, never copied; no real district data) with the clock frozen at the `src.etl.transformers.base.datetime` seam, and every entity CSV it writes is compared with `tests/snapshots/golden/<config>/` (same layout as the output dir: `csv/` for the rostering CSVs, standalone feeds at the top). The comparison is byte-for-byte with one normalization, CRLF folded to LF, because `DataLoader` writes `os.linesep` and CI runs Linux and Windows. The dated Advanced CSV zip is not compared. A parity test requires a golden dir for every bundled config and no orphan dirs; a new district's contract fixture needs one regen to join. The whole module runs in about 5 seconds.

When a change is meant to move output:

1. Make the change. `test_output_matches_golden[<config>]` fails, naming each file and its first differing line.
2. Regenerate the goldens for the configs you meant to change (omit `--config` for all of them; `make regen-golden` does all):

   ```bash
   python scripts/regen_golden.py --config sd60myedbc
   ```

   The script reruns the test with `DISTRICTSYNC_REGEN_GOLDEN=1` inside pytest, so the conftest isolation applies, and refuses under `CI`.
3. Read `git diff -- tests/snapshots/golden` and commit it with the change. The PR shows exactly which districts' rows moved; a config you did not mean to touch showing up there is the bug this gate exists to catch.

The frozen SD74 regression (`tests/test_regression_sd74.py`) is separate: it runs a frozen config copy whose dates are pinned deliberately, so never regenerate or "sync" it from here.

---

## CI

CI runs on Python 3.13 on `ubuntu-latest` (see `.github/workflows/ci.yml`) — the single supported version, matching `requires-python = ">=3.13"` in `pyproject.toml`. There is no multi-version matrix. All tests must pass on it before a PR can be merged, so run your local suite on 3.13 too — parts of the suite (e.g. `tests/test_cli_entry.py`, which imports the 3.11+ stdlib `tomllib`) cannot even be collected on older interpreters, making a local run on an old Python quietly weaker than the merge gate.

CI also runs the following quality gates on each push:

| Step | Command |
|------|---------|
| Format check | `ruff format --check src/ tests/` |
| Type check | `mypy src/ --exclude 'src/ui_flet'` (Flet UI excluded — no beta stubs) |
| Security scan | `bandit -r src/ -q` |
| Config validation | `make validate-config` (all district + tier YAML configs) |
| Dependency CVE scan | `pip-audit -r requirements.txt` (separate `dependency-audit` job, **report-only**) |

!!! note "Dependency CVE scan is report-only"
    The `dependency-audit` job runs `pip-audit` over the runtime deps in `requirements.txt` and is `continue-on-error`, so a finding never fails the build. Read it in the job's **Summary** tab (or the step log): "No known vulnerabilities found" means clean; otherwise each row names the package, installed version, advisory ID and the fix version to raise the pin to. Making it blocking (drop `continue-on-error`) is a separate decision; `tests/test_ci_dependency_audit.py` pins the current report-only shape.

!!! note "Testing district configs with non-standard filenames"
    When writing E2E tests for district configs that use non-standard filenames (e.g., SD40's CSV files with SD-40_ prefix), create fixture files in `tmp_path` using the exact filenames the district config expects. See the builders in `tests/test_contract.py`'s `_DISTRICT_SETUP` for examples.
