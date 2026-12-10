"""Tests for the config version gate + shadow logging in src/config/loader.py.

Covers:
- in-range versions (major == SUPPORTED_CONFIG_MAJOR, minor <= supported) load silently
- a different major (older OR newer) raises an actionable ValueError
- same-major newer-minor drift loads but WARNS, naming the path + both versions
- an unreadable version raises an actionable ValueError
- the version gate applies to the RESOLVED config (a _base-inherited version counts)
- user-dir files shadowing bundled configs are named in an INFO log line
- all bundled configs still load clean (no version warnings, no rejects)
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import pytest
import yaml

from src.config import loader
from src.config.loader import (
    SUPPORTED_CONFIG_MAJOR,
    SUPPORTED_CONFIG_MINOR,
    _parse_version,
    load_config,
)
from src.utils.paths import ensure_user_mappings_dir
from tests._pins import BUNDLED_CONFIG_COUNT

#: The shipped configs, read straight off disk (not via ``bundle_mappings_dir()``,
#: whose frozen-exe branch other tests monkeypatch).
BUNDLED_MAPPINGS_DIR = Path(__file__).resolve().parents[1] / "config" / "mappings"


def _discover_bundled() -> list[str]:
    """The bundled set, DERIVED (plan 0053 S13a) — never a hand-kept list.

    The hand-kept list this replaced had 19 names and silently omitted
    ``unitychristianmyedbc`` (the 20th, 2026-09-01), so neither the version-range
    sweep nor the load-clean sweep below ever saw it. Resolved through the module
    attribute so the pin's twin can monkeypatch discovery.
    """
    return loader.available_configs(BUNDLED_MAPPINGS_DIR)


ALL_BUNDLED_CONFIGS = _discover_bundled()


def _assert_the_bundled_count(names: list[str]) -> None:
    assert len(names) == BUNDLED_CONFIG_COUNT, (
        f"expected {BUNDLED_CONFIG_COUNT} bundled mapping configs (tests/_pins.py), discovered {len(names)}: {names}"
    )


LOADER_LOGGER = "src.config.loader"


@pytest.fixture
def user_mappings(monkeypatch) -> Path:
    """Isolated user mappings dir (via the autouse user_data_dir redirect).

    Also defensively clears any leaked sys.frozen / sys._MEIPASS from prior
    tests so bundle_root() correctly resolves to the project root in dev.
    """
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    return ensure_user_mappings_dir()


def _write_user_config(user_dir: Path, sis_type: str, version: object) -> Path:
    """Write a minimal _base:myedbc user config declaring ``version``."""
    data: dict = {
        "_base": "myedbc",
        "sis": "MyEducationBC",
        "district_name": f"Version gate test ({version!r})",
    }
    if version is not None:
        data["version"] = version
    path = user_dir / f"{sis_type}_mapping.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _version_records(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == LOADER_LOGGER and r.levelno >= level]


class TestInRangeSilent:
    @pytest.mark.parametrize("version", ["1.0", f"{SUPPORTED_CONFIG_MAJOR}.{SUPPORTED_CONFIG_MINOR}", "1"])
    def test_in_range_version_loads_silently(self, user_mappings, caplog, version):
        _write_user_config(user_mappings, "vgate_inrange", version)
        with caplog.at_level(logging.DEBUG, logger=LOADER_LOGGER):
            cfg = load_config("vgate_inrange")
        assert cfg.district_name.startswith("Version gate test")
        assert _version_records(caplog, logging.WARNING) == []

    def test_lower_minor_than_supported_is_silent(self, user_mappings, caplog):
        # Bundled configs span 1.0-1.11 — older minors within the major stay clean.
        _write_user_config(user_mappings, "vgate_oldminor", "1.2")
        with caplog.at_level(logging.DEBUG, logger=LOADER_LOGGER):
            load_config("vgate_oldminor")
        assert _version_records(caplog, logging.WARNING) == []


class TestDifferentMajorRejected:
    def test_older_major_raises_actionable_valueerror(self, user_mappings):
        path = _write_user_config(user_mappings, "vgate_oldmajor", "0.9")
        with pytest.raises(ValueError, match="major") as excinfo:
            load_config("vgate_oldmajor")
        msg = str(excinfo.value)
        assert str(path) in msg
        assert "0.9" in msg
        assert f"{SUPPORTED_CONFIG_MAJOR}.{SUPPORTED_CONFIG_MINOR}" in msg
        assert "DistrictSync team" in msg  # actionable remedy

    def test_newer_major_raises_actionable_valueerror(self, user_mappings):
        _write_user_config(user_mappings, "vgate_newmajor", "2.0")
        with pytest.raises(ValueError, match="cannot drive a conversion"):
            load_config("vgate_newmajor")

    def test_rejected_config_never_validates(self, user_mappings):
        # The gate fires BEFORE Pydantic — even a schema-broken future config
        # gets the version message, not confusing field errors.
        path = user_mappings / "vgate_broken_mapping.yaml"
        path.write_text(
            yaml.safe_dump({"version": "3.0", "sis": "X", "totally_unknown_shape": True}),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="major version"):
            load_config("vgate_broken")


class TestMinorDriftWarns:
    def test_newer_minor_loads_with_warning(self, user_mappings, caplog):
        newer_minor = f"{SUPPORTED_CONFIG_MAJOR}.{SUPPORTED_CONFIG_MINOR + 33}"
        path = _write_user_config(user_mappings, "vgate_drift", newer_minor)
        with caplog.at_level(logging.WARNING, logger=LOADER_LOGGER):
            cfg = load_config("vgate_drift")
        assert cfg.district_name.startswith("Version gate test")
        warnings = _version_records(caplog, logging.WARNING)
        assert len(warnings) == 1
        message = warnings[0].getMessage()
        assert str(path) in message
        assert newer_minor in message
        assert f"{SUPPORTED_CONFIG_MAJOR}.{SUPPORTED_CONFIG_MINOR}" in message


class TestUnreadableVersionRejected:
    @pytest.mark.parametrize("version", ["abc", "v1.0", "1.x", ""])
    def test_garbage_version_raises(self, user_mappings, version):
        _write_user_config(user_mappings, "vgate_garbage", version)
        with pytest.raises(ValueError, match="unreadable version"):
            load_config("vgate_garbage")


class TestBareScalarVersionRejected:
    """PyYAML collapses a bare-float ``version: 1.10`` to the float 1.1 — minor 10
    silently reads as minor 1 and the newer-minor WARNING never fires. The gate
    therefore requires the STRING form; a bare scalar fails loud at the source."""

    @pytest.mark.parametrize("version", [1.0, 1.9, 1.1, 1])
    def test_bare_scalar_version_rejected_with_quoting_remedy(self, user_mappings, version):
        _write_user_config(user_mappings, "vgate_barefloat", version)
        with pytest.raises(ValueError, match="bare YAML scalar") as excinfo:
            load_config("vgate_barefloat")
        assert "quote it as a string" in str(excinfo.value)

    def test_quoted_minor_ten_parses_as_minor_ten_not_one(self):
        """'1.10' must read as minor TEN — the exact fact the float form swallows.

        Asserted on the parser rather than on the warning, because the warning
        depends on where SUPPORTED_CONFIG_MINOR happens to sit (it reached 10
        with `class_rostering_grades`, so '1.10' is now IN range and correctly
        silent). The trailing-zero fact this class exists for is version-gate
        independent, so it is now pinned that way.
        """
        assert _parse_version("1.10", Path("vgate_minorten_mapping.yaml")) == (1, 10)
        # …and the float form the quoting rule exists to forbid really does lose it.
        assert float("1.10") == 1.1

    def test_quoted_two_digit_minor_above_supported_fires_the_newer_minor_warning(self, user_mappings, caplog):
        """A TWO-DIGIT minor above the supported one still warns (bump-proof).

        Symbolic in SUPPORTED_CONFIG_MINOR so a future bump cannot silently turn
        this row green-by-inclusion, while staying two-digit — the shape whose
        bare-float spelling would collapse.
        """
        newer = f"{SUPPORTED_CONFIG_MAJOR}.{SUPPORTED_CONFIG_MINOR + 10}"
        _write_user_config(user_mappings, "vgate_minortwodigit", newer)
        with caplog.at_level(logging.DEBUG, logger=LOADER_LOGGER):
            load_config("vgate_minortwodigit")
        warnings = _version_records(caplog, logging.WARNING)
        assert len(warnings) == 1
        assert newer in warnings[0].getMessage()


class TestSD83DeclaresTheClassRosteringMinor:
    """SD83 is the one bundled config that opts into `class_rostering_grades`,
    and since 2026-09-14 also the first (and only) consumer of Staff-entity
    `row_filters` + the `normalize_staff_role` transform.

    Its declared version must be the QUOTED string '1.12' — the value a bare YAML
    float would collapse to 1.12's neighbours, and the reason 1.10 was quoted in
    the first place — and it must load with no version warning (pinned in
    aggregate by `test_all_bundled_configs_load_clean` too).
    """

    def test_sd83_version_is_the_quoted_string_one_twelve(self):
        raw = yaml.safe_load((BUNDLED_MAPPINGS_DIR / "sd83myedbc_mapping.yaml").read_text(encoding="utf-8"))
        assert isinstance(raw["version"], str), "a bare YAML float would drop the trailing digit"
        assert raw["version"] == "1.12"
        assert _parse_version(raw["version"], Path("sd83myedbc_mapping.yaml")) == (1, 12)

    def test_sd83_opts_into_class_rostering_grades(self):
        """Positive pin: `GlobalConfig` does not forbid extras, so a typo'd key
        would be silently dropped and SD83 would roster grades 9-12 anyway."""
        assert load_config("sd83myedbc").global_config.class_rostering_grades == "homeroom"

    def test_sd83_staff_row_filters_and_role_transform_survive_to_raw_dict(self):
        """`EntityConfig` does not forbid extras either, so a typo'd `row_filters`
        (or a Role spec the validator classified as something else) would be
        silently dropped and SD83 would ship courtesy-title rows with a
        flag-derived role. Assert the shape the TRANSFORMER actually receives.

        Asserted as EQUALITY, not membership, so the `Staff Status` filter this
        config deliberately does NOT carry cannot creep back: employment is owned
        by `StaffTransformer.filter_departed_staff`, which is data-keyed for every
        district and fails OPEN, where `row_filters` fails CLOSED and would deliver
        an empty `Staff.csv` the day SD83 respells its statuses (DECISIONS
        2026-09-14).
        """
        staff = load_config("sd83myedbc").to_raw_dict()["mappings"]["Staff"]
        assert staff["row_filters"] == [{"column": "Prefix", "include": ["Teacher", "Administrator"]}]
        assert staff["field_map"]["Role"] == {"column": "Prefix", "transform": "normalize_staff_role"}

    def test_no_other_bundled_config_gained_staff_row_filters(self):
        """Scoped-change pin: this slice must not have widened any other district's
        Staff entity. A `_base: myedbc` sibling inheriting a filter it was never
        meant to have would silently shrink that district's Staff.csv."""
        for sis in ALL_BUNDLED_CONFIGS:
            staff = load_config(sis).to_raw_dict()["mappings"].get("Staff")
            if staff is None or sis == "sd83myedbc":
                continue
            assert not staff.get("row_filters"), f"{sis} unexpectedly gained Staff row_filters"
            assert staff["field_map"]["Role"] == {"column": "Teaching Staff", "transform": "map_role"}


class TestDeclaredRangeVersusSupported:
    """The constant and the prose beside it stay in a PINNED relationship.

    `SUPPORTED_CONFIG_MINOR` tracks what THIS BUILD understands; `loader.py`'s
    comment tracks what the BUNDLED CONFIGS DECLARE. The two MAY legitimately
    diverge (minor 11 landed with plan 0042 1b ahead of any consumer, and this
    class originally pinned that lag); they CONVERGED on 2026-08-31 when
    sd27/sd38 — the first `student_rostering_grades` districts — declared
    '1.11' and moved the prose with them, and stayed converged at 1.12 (sd83's
    Staff row_filters + `normalize_staff_role`, which shipped alongside their
    only consumer), 1.13 (sd51's `blended_classes` opt-out, which shipped
    alongside its only consumer), 1.14 (sd45's `class_id_year`, released in
    v3.26.0, likewise) and 1.15 (sd40's Classes `session_components`
    declaration, plan 0053 S10 — built as 1.14 and moved up on merging
    v3.26.0, likewise) 1.16 (sd74's `coteachers_include_non_primary`, DSYNC-86) and 1.17 (sd74's field-mapping `fallback`, DSYNC-124,
    likewise). What must always hold: no bundled
    config declares ABOVE the supported minor, and the prose matches the real
    declared range rather than the constant.
    """

    LOADER_SOURCE = Path(__file__).resolve().parents[1] / "src" / "config" / "loader.py"

    @staticmethod
    def _declared_versions() -> list[tuple[int, int]]:
        versions = []
        for sis in ALL_BUNDLED_CONFIGS:
            raw = yaml.safe_load((BUNDLED_MAPPINGS_DIR / f"{sis}_mapping.yaml").read_text(encoding="utf-8"))
            declared = raw.get("version")
            if declared is not None:
                versions.append(_parse_version(declared, Path(f"{sis}_mapping.yaml")))
        return versions

    def test_the_supported_minor_covers_every_declared_version(self):
        """The gate only warns on a minor ABOVE the supported one, so every bundled
        config must declare AT OR BELOW it — and since 2026-08-31 the highest
        declared version IS the supported one (sd27/sd38 declare '1.11', the first
        consumers of `student_rostering_grades`). A future forward-looking bump
        makes the second assertion a strict <= again; a config declaring past the
        constant fails here before it can ship a warning to every install."""
        highest = max(self._declared_versions())
        assert highest == (SUPPORTED_CONFIG_MAJOR, 17)
        assert highest <= (SUPPORTED_CONFIG_MAJOR, SUPPORTED_CONFIG_MINOR)

    def test_the_loader_prose_matches_the_range_the_bundled_configs_DECLARE(self):
        """A literal copied out of the data it describes needs a parity test:
        the comment says '1.0–1.10', and that must stay the real declared range
        rather than drifting to the constant."""
        source = self.LOADER_SOURCE.read_text(encoding="utf-8")
        match = re.search(r"which declare (\d+)\.(\d+)[–-](\d+)\.(\d+) today", source)
        assert match, "the declared-range prose beside SUPPORTED_CONFIG_MINOR has moved or been reworded"
        lowest, highest = min(self._declared_versions()), max(self._declared_versions())
        assert (int(match.group(1)), int(match.group(2))) == lowest
        assert (int(match.group(3)), int(match.group(4))) == highest


class TestInheritedVersion:
    def test_version_inherited_from_base_is_gated_in_range(self, user_mappings, caplog):
        # No own version → resolves to the bundled myedbc version (in range) → silent.
        _write_user_config(user_mappings, "vgate_inherit", None)
        with caplog.at_level(logging.DEBUG, logger=LOADER_LOGGER):
            cfg = load_config("vgate_inherit")
        assert cfg.district_name.startswith("Version gate test")
        assert _version_records(caplog, logging.WARNING) == []

    def test_override_to_bad_major_rejected_despite_good_base(self, user_mappings):
        _write_user_config(user_mappings, "vgate_badchild", "0.1")
        with pytest.raises(ValueError, match="major"):
            load_config("vgate_badchild")


class TestShadowLogging:
    def test_user_dir_shadowing_bundled_logs_info_naming_both_paths(self, user_mappings, caplog):
        user_path = _write_user_config(user_mappings, "sd40myedbc", "1.0")
        with caplog.at_level(logging.INFO, logger=LOADER_LOGGER):
            load_config("sd40myedbc")
        shadow_lines = [
            r.getMessage() for r in caplog.records if r.name == LOADER_LOGGER and "shadows" in r.getMessage()
        ]
        assert len(shadow_lines) >= 1
        assert str(user_path) in shadow_lines[0]
        assert "sd40myedbc_mapping.yaml" in shadow_lines[0]
        # Both tiers named: the winning user path and the hidden bundled path differ.
        assert shadow_lines[0].count("sd40myedbc_mapping.yaml") >= 2

    def test_user_only_config_logs_no_shadow_line(self, user_mappings, caplog):
        _write_user_config(user_mappings, "vgate_noshadow", "1.0")
        with caplog.at_level(logging.INFO, logger=LOADER_LOGGER):
            load_config("vgate_noshadow")
        assert all("shadows" not in r.getMessage() for r in caplog.records if r.name == LOADER_LOGGER)


class TestTheBundledSetIsPinned:
    """The derived list is only as good as its count pin: a deleted or unregistered
    config must turn this red, not silently shrink every sweep in this file."""

    def test_the_derived_bundled_set_has_the_pinned_count(self):
        _assert_the_bundled_count(ALL_BUNDLED_CONFIGS)

    def test_the_derived_set_includes_the_config_the_hand_kept_list_missed(self):
        assert "unitychristianmyedbc" in ALL_BUNDLED_CONFIGS

    def test_twin_a_discovery_that_lost_one_config_fails_the_pin(self, monkeypatch):
        nineteen = ALL_BUNDLED_CONFIGS[: BUNDLED_CONFIG_COUNT - 1]
        monkeypatch.setattr(loader, "available_configs", lambda *_a, **_kw: list(nineteen))
        with pytest.raises(AssertionError, match="discovered"):
            _assert_the_bundled_count(_discover_bundled())


class TestBundledConfigsStayClean:
    @pytest.mark.parametrize("sis_type", ALL_BUNDLED_CONFIGS)
    def test_bundled_config_loads_without_version_noise(self, user_mappings, caplog, sis_type):
        with caplog.at_level(logging.INFO, logger=LOADER_LOGGER):
            cfg = load_config(sis_type)
        assert cfg.mappings  # validated + non-empty
        assert _version_records(caplog, logging.WARNING) == []
        assert all("shadows" not in r.getMessage() for r in caplog.records if r.name == LOADER_LOGGER)
