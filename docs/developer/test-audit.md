# Test-suite audit (DSYNC-134, 2026-12-14)

The owner asked for an overlap and bloat report before the repo goes private. This slice removes only **clear duplicates**: tests that assert the same behaviour on the same inputs as a test that stays. Everything else is a list for the owner. Anything the per-config golden snapshots will cover waits until they merge.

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

## For the owner: near-duplicates (merge, don't delete)

Each has one small distinct assertion, so merging them needs a judgement call:
- `test_transform_base.py::TestApplyRowFilters::test_an_observed_header_never_reaches_the_message_or_the_log` and the `row_filters` case in `test_etl_errors.py`.
- `test_config_version_gate.py::TestSD83DeclaresTheClassRosteringMinor::test_sd83_opts_into_class_rostering_grades` and `test_config.py::TestClassRosteringGradesWiring::test_shipped_sd83_carries_the_key_through_to_raw_dict`.
- `test_loader.py::TestDataLoader::test_utf8_bom_written` and `::test_studentattendance_written_without_bom`.
- `test_ui_flet_run_history.py::TestBannerRowAgreement::test_latest_row_verdict_agrees_with_banner` and the parity file's `TestStrictAgreement` (one input differs).
- `test_grade_mapping.py::TestGradeToCeds::test_case_insensitive` asserts only "not UG"; fold its "pre-k" case into `test_known_mappings`.

## For the owner: covered by the cross-district tests today

- `test_pipeline_e2e_districts.py::TestSD48Pipeline::test_sd48_full_pipeline_produces_all_outputs`, `::TestSD74Pipeline::test_sd74_full_pipeline_produces_all_outputs` and `test_pipeline_e2e.py::TestEndToEndPipeline::test_full_pipeline_produces_all_outputs`. All three are covered by `test_contract.py::TestOutputSchemaContract::test_exactly_the_expected_csvs_are_emitted[<sis>]`, which checks the exact file set in both directions.
- `test_pipeline_e2e.py::…::test_output_field_order_matches_config` is weaker than `test_contract.py::test_column_order_matches_contract`.
- The BOM checks in `test_pipeline_e2e.py` and `test_regression_sd74.py` are covered by `test_contract.py::TestOnDiskEncodingContract` and `test_loader.py`.
- In `test_regression_sd74.py`, `test_all_five_output_files_exist`, `test_student_emails_use_sd74_domain` and `test_classes_have_fixed_dates` are covered by the whole-frame `*_matches_golden` tests. Row-count and column-name tests duplicate them too, but their failure messages are clearer.

## Wait for the per-config goldens

- All of `test_pipeline_e2e_districts.py` (7 tests).
- The value checks in `test_pipeline_e2e.py`: active-only counts, grade "3" → "03", class ID "_2026", both enrollment roles.
- `test_contract.py` (399 tests, 17 × 21 configs). It is cheap per case, and several of the 17 will be redundant once whole-frame goldens exist; revisit it then.
- Keep `test_regression_sd74.py`. It pins the deliberately frozen SD74 config, which the new goldens do not.

## For the owner: low-value doc-parity tests

Most parity tests guard copy that users act on; keep those. These pin prose nothing depends on:

| Test | Why low value |
|---|---|
| `test_output_contract_doc.py::test_the_open_owner_questions_are_stated_verbatim` | full text of open questions; any rewording is red |
| `test_output_contract_doc.py::test_the_answered_question_is_no_longer_posed`, `::test_the_confirmed_stamp_appears_on_exactly_the_two_owner_confirmed_columns`, `::test_no_dated_confirmation_stamp_escapes_the_two_owner_rows` | writing-process rules for one doc |
| `test_creator_doc_copy_parity.py::test_the_qa_checklist_prose_count_matches_its_table` | "thirty-four" equals the row count |
| `test_partner_doc_schedule_copy_parity.py::test_the_unshareable_consequence_survives_in_both_docs` | phrase match, including CHANGELOG |
| `test_partner_doc_schedule_copy_parity.py::test_the_retired_coaching_is_gone_from_the_partner_page` | guards wording already removed; keeps growing |
| `test_ui_flet_band_copy_parity.py` (the `QUICK_*` rows, 13 cases) | its own docstring calls some rows near-trivially true |
| `test_it_deployment_doc_parity.py::test_the_guide_states_what_is_not_live_yet` | pins a temporary disclaimer |

## Heaviest files (collected cases)

`test_contract.py` 399 · `test_ui_flet_config_editor.py` 321 · `test_ui_flet_home_status.py` 313 · `test_ui_flet_creator_flow.py` 303 · `test_bc_district_domains.py` 277 · `test_ui_flet_setup_flow.py` 249 · `test_etl_outcomes.py` 221 · `test_config_authoring.py` 200 · `test_config.py` 199 · `test_ui_flet_home_history_parity.py` 188 (84 from two `TestNoSeverityInversion` tests).
