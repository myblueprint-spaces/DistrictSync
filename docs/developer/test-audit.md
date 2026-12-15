# Test-suite audit (DSYNC-134, 2026-12-14)

The owner asked for an overlap and bloat report before the repo goes private. This slice removes only **clear duplicates**: tests that assert the same behaviour on the same inputs as a test that stays. Everything else was a list for the owner; the second slice (DSYNC-138, below) acted on it.

## Size and speed

- **12,010 tests** are collected in 224 files. Another 1,177 benchmark and drift-matrix tests are deselected by default. The earlier figure of 7,875 was stale.
- Local serial run on the owner's Windows machine: 11,845 passed, 104 skipped, in **24 min 36 s**, with **96.34%** coverage (gate: 80%).
- CI ubuntu `test` job, before DSYNC-133: about 11.5 minutes of pytest inside a 13.5-minute job.
- The time is spread thinly. No single test takes more than 8 seconds; the slowest 50 add up to about 3 minutes. They are almost all Flet UI flows that build real screens: `test_ui_flet_creator_flow.py`, `test_ui_flet_activation_gate.py` and `test_ui_flet_mapping_catalog.py`. Subprocess-import probes (`test_identity_pii_guards.py`, `test_entry_logging.py`, `test_installed_flavour.py`) and `test_etl_errors.py::TestTheTaxonomyMovedOutOfThePipeline` (an AST walk, 5.4 s) make up the rest. The fix for wall time is `pytest -n auto` (DSYNC-133), not deletion.

## Removed in this slice (21 tests)

| Removed | Kept (covers it) |
|---|---|
| `test_ui_flet_run_history.py::TestClassifyLatestReason` (8): `test_failed_etl`, `test_missing_status_is_failed_etl`, `test_failed_delivery`, `test_anomaly`, `test_data_warnings`, `test_clean`, `test_failed_etl_precedes_all`, `test_staleness_is_not_a_reason` | `test_ui_flet_home_status.py::TestClassifyLatestReason`: same helper (`_record`), same inputs. The run-history-only precedence tests stay. |
| `test_ui_flet_run_history.py::TestVerdictForReason` (2) | `test_ui_flet_home_status.py::TestVerdictForReason` |
| `test_ui_flet_run_history.py::TestBannerStalenessReuse::test_failed_precedes_staleness` | `test_ui_flet_home_history_parity.py::TestTheStalenessEscape::test_staleness_never_downgrades_a_failure_on_either_surface` |
| `test_ui_flet_run_history.py::TestBannerStalenessReuse::test_within_window_clean_latest_is_healthy` | same file, `TestBannerLatestRules::test_clean_delivered_is_healthy` |
| `test_property_based.py`: `test_grade_to_ceds_always_returns_string`, `test_grade_to_ceds_never_returns_empty_string` | `test_grade_to_ceds_only_ever_returns_a_CEDS_OUTPUT_code` (same strategy; every CEDS code is a non-empty string) |
| `test_property_based.py::test_single_digit_grades_produce_zero_padded_result` | `test_ceds_integer_grades_are_zero_padded` (exact equality, 1 to 13) |
| `test_property_based.py::test_grade_to_ceds_with_none_like_values` | `test_grade_to_ceds_range_holds_for_null_like_values_too` (same values, stronger assertion) |
| `test_transform_base.py::TestApplyRowFilters::test_and_combines_two_filters` | `::test_the_twin_all_filter_columns_present_filters_exactly_as_before` |
| `test_config.py::TestStudentRosteringGradesShape::test_BOTH_new_keys_reject_an_empty_list` | the two per-key empty-list tests, which also check the message |
| `test_config.py::TestLoadConfig::test_nonexistent_config_raises` | `test_config_loader_multi_dir.py::TestMissingConfig::test_raises_with_search_path_hint` |
| `test_config.py::TestActiveEntities::test_real_config_matches_enabled_list` | `TestEnabledEntities` (SD51's list, pinned twice) |
| `test_extractor.py::TestDataExtractor::test_empty_file_yields_an_empty_frame_not_an_error` | `::TestAnEmptyExportIsNoRecordsNotAParseFailure::test_an_empty_export_loads_as_an_empty_frame` |
| `test_registry.py::TestGetTransformer::test_unknown_entity_does_not_raise` | `::test_unknown_entity_returns_default_transformer` (type check implies not None) |
| `test_ui_flet_humanization_sweep.py::TestRunRowSweep::test_run_row_has_no_error_field` | `test_ui_flet_run_history.py::TestPrivacyNoLeak::test_runrow_has_no_error_attribute` (also checks `log_path`) |

## Second slice (DSYNC-138, 2026-12-15): the owner list, acted on

The owner asked to proceed with the list below once the per-config golden snapshots (DSYNC-131, `tests/test_golden_snapshots.py`) had landed. The goldens run every bundled config against its `test_contract.py` fixture and compare every output CSV byte for byte, so a value check on that same pipeline is redundant. Net: collected cases **12,020 → 11,978 (−42)**, no assertion lost without a named cover.

### Removed: covered by the goldens or the contract sweep

| Removed | Kept (covers it) |
|---|---|
| `test_pipeline_e2e_districts.py`, whole file (7): SD48 and SD74 file set, row counts, no `.tmp_*` left | `test_golden_snapshots.py::test_output_matches_golden[sd48myedbc]` and `[sd74myedbc]` (every row, under each district's own file names); `test_contract.py::test_exactly_the_expected_csvs_are_emitted`; `test_cli.py::test_no_tmp_dir_left_after_success` and `test_loader.py::TestAtomicWriteRollback` |
| `test_pipeline_e2e.py`, whole file (11): file set, active-only count, grade `3` → `03`, class ID `_2026`, both enrollment roles, staff/family/classes/enrollments counts, field order, BOM | `test_output_matches_golden[myedbc]` (every value: the exact grades, class IDs and roles); `test_contract.py::test_exactly_the_expected_csvs_are_emitted`, `::test_column_order_matches_contract`, `::TestOnDiskEncodingContract`. Unit-level: `test_transform_students.py` (grade padding), `test_class_id_year.py` (the `_<end year>` suffix). The same synthetic input still runs end to end in `test_pipeline_parity.py`. |
| `test_regression_sd74.py`: `test_all_five_output_files_exist`, `test_student_emails_use_sd74_domain`, `test_output_files_have_utf8_bom` | same file's whole-frame `*_matches_golden` tests (a missing file fails them; emails are values in the frame); BOM: `test_contract.py::TestOnDiskEncodingContract` and `test_loader.py` |

Kept on purpose:
- **`test_contract.py`, all of it.** Its checks state the published output contract and the product rules (staff roles, departed staff, guardians only, zero orphans, district quirks). A golden regen accepts whatever the run writes, so a contract break would pass review as a "snapshot update"; these checks are what turns it red.
- **`test_regression_sd74.py`** keeps its row-count, column-name and whole-frame tests, and `test_classes_have_fixed_dates`: it is the only test of the frozen SD74 config, and its dates are pinned deliberately, so a regen of its golden output must not be able to absorb a "synced" config.

### Merged near-duplicates

| Removed | Merged into |
|---|---|
| `test_transform_base.py::TestApplyRowFilters::test_an_observed_header_never_reaches_the_message_or_the_log` | `test_etl_errors.py::TestNoObservedHeaderReachesAMessageOrALog` (the `row_filters` site, same call); its non-vacuity line (the sentinel is in the frame) moved into that class's twin |
| `test_config_version_gate.py::TestSD83DeclaresTheClassRosteringMinor::test_sd83_opts_into_class_rostering_grades` | `test_config.py::TestClassRosteringGradesWiring::test_shipped_sd83_carries_the_key_through_to_raw_dict`, which now asserts the model attribute AND the raw dict |
| `test_loader.py::TestDataLoader::test_utf8_bom_written` | `::test_studentattendance_written_without_bom`, which now also writes a non-rostering entity with a non-ASCII value and checks its BOM and round-trip |
| `test_ui_flet_run_history.py::TestBannerRowAgreement` (5) | `test_ui_flet_home_history_parity.py::TestStrictAgreement` (every reason, equality); the one extra input, a stale clean record, is `::TestTheStalenessEscape::test_a_stale_clean_run_is_amber_on_BOTH_banners_and_healthy_on_the_row` (exact verdicts) |
| `test_grade_mapping.py::TestGradeToCeds::test_case_insensitive` (asserted only "not UG") | `::test_known_mappings` gained `k` → `KG`, `kindergarten` → `KG`, `pre-k` → `PK` (exact values) |

### Removed: low-value doc-parity tests

| Removed | Note |
|---|---|
| `test_output_contract_doc.py::test_the_open_owner_questions_are_stated_verbatim` (10), `::test_the_answered_question_is_no_longer_posed`, `::test_no_dated_confirmation_stamp_escapes_the_two_owner_rows` | The question texts and the doc-wide stamp count go with them. The machine-readable `Q5-status:` line stays pinned (another test reads it). |
| `test_creator_doc_copy_parity.py::test_the_qa_checklist_prose_count_matches_its_table` | |
| `test_it_deployment_doc_parity.py::test_the_guide_states_what_is_not_live_yet` | Its one negative assertion stays as `::test_the_guide_never_says_updates_install_automatically_yet`: auto-update is still not live, and an admin reading the guide would act on that claim. |

Kept after the review, although the DSYNC-134 list named them, because each guards something a reader acts on or a trust status, not prose:
- `test_output_contract_doc.py::test_the_confirmed_stamp_appears_on_exactly_the_two_owner_confirmed_columns`. Only the owner may mark a contract column as confirmed against the live importer; nothing else reads the Status values.
- `test_partner_doc_schedule_copy_parity.py::test_the_unshareable_consequence_survives_in_both_docs`. The owner's 2026-09-21 decision removed the gMSA "untested" hedge on condition that this one-way warning stays pinned (`machine-scope.md` says so).
- `test_partner_doc_schedule_copy_parity.py::test_the_retired_coaching_is_gone_from_the_partner_page`. It keeps advice that is wrong for a service account ("Log on as a batch job" on the password path) off the troubleshooting page.

**Not removed: `test_ui_flet_band_copy_parity.py`'s `QUICK_*` rows.** They are not separate test cases: the three labels are entries in the per-doc parametrized checks, so dropping them saves no case and no time. Dropping the family would also un-pin "Convert now", an authored button label four docs tell users to click, which is the kind of copy this audit keeps. Dropping only the two weak labels would need a hand-written exclusion list, which that file's docstring rules out.

### Wall time

`make check-full` / `python scripts/dev.py check-full` already runs pytest with `-n auto` when pytest-xdist is installed (DSYNC-133; `pytest-xdist` is in `requirements-dev.txt`). The suite passes under xdist with no order-dependent tests to fix: the module- and class-scoped fixtures build their own `tmp_path_factory` dirs and patch the profile path. Measured on the owner's Windows machine (22 logical CPUs), full pytest with coverage:

| Run | Tests | Wall time |
|---|---|---|
| Serial, before (DSYNC-134) | 11,845 passed, 104 skipped | 24 min 36 s |
| `-n auto`, after (DSYNC-138) | 11,872 passed, 106 skipped | 12 min 5 s (the whole `check-full`: 12 min 43 s) |

Coverage is unchanged at 96.34%. Most of the time saved comes from xdist, not from the removals.

## Heaviest files (collected cases)

`test_contract.py` 399 · `test_ui_flet_config_editor.py` 321 · `test_ui_flet_home_status.py` 313 · `test_ui_flet_creator_flow.py` 303 · `test_bc_district_domains.py` 277 · `test_ui_flet_setup_flow.py` 249 · `test_etl_outcomes.py` 221 · `test_config_authoring.py` 200 · `test_config.py` 199 · `test_ui_flet_home_history_parity.py` 188 (84 from two `TestNoSeverityInversion` tests).
