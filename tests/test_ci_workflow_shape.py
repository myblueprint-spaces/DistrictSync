"""Workflow shape and cost guardrails (DSYNC-133).

The repo goes private within months and GitHub-hosted minutes will be billed (Windows 2x,
macOS 10x), so CI runs only what is necessary: a fast gate on a pull request, the full suite
on main and on tags (docs/developer/ci-costs.md). Each pin below is a rule whose silent loss
would cost money (a 90-day artifact, an uncancelled PR run, a full suite per push) or a gate
(a release that no longer waits for Windows).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"
ALL_WORKFLOWS = sorted(WORKFLOWS.glob("*.yml"))
MAX_RETENTION_DAYS = 7


def _load(path: Path) -> dict[Any, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _on(doc: dict[Any, Any]) -> dict[str, Any]:
    on = doc.get("on", doc.get(True))  # PyYAML reads a bare `on:` key as True
    return on if isinstance(on, dict) else {name: None for name in ([on] if isinstance(on, str) else on)}


def _steps(doc: dict[Any, Any]) -> list[dict[str, Any]]:
    return [step for job in doc["jobs"].values() for step in job.get("steps") or []]


CI = _load(WORKFLOWS / "ci.yml")
CI_JOBS = CI["jobs"]


def _ci_step(job: str, name: str) -> dict[str, Any]:
    return next(s for s in CI_JOBS[job]["steps"] if s.get("name") == name)


def _load_changes() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_changes", REPO / "scripts" / "ci_changes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


changes = _load_changes()


# --- cost guardrails ---------------------------------------------------------------------


def test_every_workflow_is_read() -> None:
    names = {p.name for p in ALL_WORKFLOWS}
    assert {"ci.yml", "flet-verify.yml", "flet-pack.yml", "release.yml"} <= names


@pytest.mark.parametrize("path", ALL_WORKFLOWS, ids=lambda p: p.name)
def test_every_artifact_upload_has_a_short_explicit_retention(path: Path) -> None:
    """Without retention-days an artifact lives 90 days against the storage quota."""
    uploads = [s for s in _steps(_load(path)) if "actions/upload-artifact" in str(s.get("uses", ""))]
    for step in uploads:
        days = step.get("with", {}).get("retention-days")
        assert isinstance(days, int), f"{path.name}: {step['with'].get('name')} has no retention-days"
        assert 1 <= days <= MAX_RETENTION_DAYS, f"{path.name}: {step['with'].get('name')} keeps {days} days"


def test_the_retention_rule_sees_the_uploads() -> None:
    """Positive twin: the uploads exist, so the rule above is not vacuously green."""
    names = {
        s["with"]["name"]
        for p in ALL_WORKFLOWS
        for s in _steps(_load(p))
        if "actions/upload-artifact" in str(s.get("uses", ""))
    }
    assert "DistrictSync-windows-msi-rehearsal" in names
    assert "DistrictSync-windows-msi-signed" in names


@pytest.mark.parametrize("path", ALL_WORKFLOWS, ids=lambda p: p.name)
def test_every_pull_request_workflow_cancels_superseded_runs(path: Path) -> None:
    doc = _load(path)
    if "pull_request" not in _on(doc):
        pytest.skip("not a pull-request workflow")
    concurrency = doc.get("concurrency") or {}
    assert "github.event.pull_request.number" in str(concurrency.get("group")), path.name
    assert concurrency.get("cancel-in-progress") == "${{ github.event_name == 'pull_request' }}", path.name


def test_no_workflow_uses_pull_request_target() -> None:
    """A fork's code must never run with repo secrets (RC4)."""
    for path in ALL_WORKFLOWS:
        assert "pull_request_target" not in _on(_load(path)), path.name


# --- the lean CI shape ---------------------------------------------------------------------


def test_ci_runs_on_pull_requests_main_tags_and_dispatch() -> None:
    on = _on(CI)
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["tags"] == ["v*"]
    assert "pull_request" in on and "workflow_dispatch" in on


def test_a_pull_request_runs_the_gate_list_not_the_full_suite() -> None:
    gate = _ci_step("test", "Run the pull-request test gate")
    assert gate["if"] == "github.event_name == 'pull_request'"
    assert "python scripts/dev.py select gate" in gate["run"]
    full = _ci_step("test", "Run tests with coverage")
    assert full["if"] == "github.event_name != 'pull_request'"
    assert "pytest tests/" in full["run"] and "--cov-fail-under=80" in full["run"]


@pytest.mark.parametrize(
    "name",
    [
        "Check for plaintext email addresses",
        "Lint with ruff",
        "Check formatting with ruff",
        "Type-check with mypy",
        "Security scan with bandit",
        "Validate all mapping configs",
    ],
)
def test_the_fast_gate_checks_run_on_every_event(name: str) -> None:
    assert "if" not in _ci_step("test", name), name


def test_bandit_keeps_its_config() -> None:
    assert "-c pyproject.toml" in _ci_step("test", "Security scan with bandit")["run"]


def test_windows_never_runs_on_a_pull_request_and_follows_its_paths() -> None:
    job = CI_JOBS["test-windows"]
    assert job["runs-on"] == "windows-latest"
    assert job["needs"] == "test"
    assert "github.event_name != 'pull_request'" in job["if"]
    assert "needs.test.outputs.windows == 'true'" in job["if"]


def test_drift_matrix_follows_its_paths_and_adds_windows_only_on_tags_and_dispatch() -> None:
    job = CI_JOBS["drift-matrix"]
    assert job["if"] == "needs.test.outputs.drift == 'true'"
    os_expr = job["strategy"]["matrix"]["os"]
    # a dispatch from main is NOT a main push: it runs both OSes (review finding)
    assert (
        "github.event_name == 'pull_request' || (github.event_name == 'push' && github.ref == 'refs/heads/main')"
        in os_expr
    )
    assert '["ubuntu-latest"]' in os_expr and '["ubuntu-latest","windows-latest"]' in os_expr


def test_the_legs_step_feeds_the_job_outputs() -> None:
    step = _ci_step("test", "Decide the optional legs")
    assert step["id"] == "legs"
    assert "python scripts/ci_changes.py" in step["run"]
    assert CI_JOBS["test"]["outputs"] == {
        "windows": "${{ steps.legs.outputs.windows }}",
        "drift": "${{ steps.legs.outputs.drift }}",
    }
    checkout = CI_JOBS["test"]["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0  # the diff needs the base commit


def test_the_report_only_audit_skips_pull_requests() -> None:
    assert CI_JOBS["dependency-audit"]["if"] == "github.event_name != 'pull_request'"


def test_macos_never_runs_outside_a_release() -> None:
    flet_pack = _load(WORKFLOWS / "flet-pack.yml")
    assert flet_pack[True]["workflow_call"]["inputs"]["macos"]["default"] is False  # a new caller opts in
    verify = _load(WORKFLOWS / "flet-verify.yml")["jobs"]["pack"]["with"]
    assert verify["macos"] is False
    release = _load(WORKFLOWS / "release.yml")["jobs"]["build-flet"]["with"]
    assert release["macos"] == "${{ github.event_name == 'push' || inputs.msi_path == 'release-shape' }}"


def test_a_tag_release_waits_on_the_tags_own_ci_run() -> None:
    """The tag's run is the one with Windows and both drift legs; a main run may have skipped them."""
    gate = _load(WORKFLOWS / "release.yml")["jobs"]["ci-green"]["steps"][0]["run"]
    assert '--branch "${GITHUB_REF#refs/tags/}"' in gate
    assert "--workflow ci.yml" in gate


# --- scripts/ci_changes.py ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["docs/developer/release.md"], {"windows": False, "drift": False}),
        (["src/ui_flet/screens/home.py"], {"windows": False, "drift": False}),
        (["src/etl/loader.py"], {"windows": True, "drift": True}),
        (["src/scheduler/windows.py"], {"windows": True, "drift": False}),
        (["src/etl/pipeline.py"], {"windows": False, "drift": True}),
        (["config/mappings/sd40myedbc_mapping.yaml"], {"windows": False, "drift": True}),
        (["src/config/app_config.py"], {"windows": True, "drift": True}),
        (["requirements-dev.txt"], {"windows": True, "drift": True}),
        ([], {"windows": False, "drift": False}),
        (None, {"windows": True, "drift": True}),
    ],
)
def test_legs_for(paths: list[str] | None, expected: dict[str, bool]) -> None:
    assert changes.legs_for(paths) == expected


@pytest.mark.parametrize(
    "test_file",
    ["tests/test_dpapi.py", "tests/test_provisioning.py", "tests/test_paths.py", "tests/test_install_kind.py"],
)
def test_a_test_file_with_windows_only_tests_runs_the_windows_leg(test_file: str) -> None:
    """Review finding: those tests run nowhere else on CI."""
    assert changes.legs_for([test_file])["windows"] is True


def test_a_test_file_without_windows_only_tests_does_not() -> None:
    assert changes.legs_for(["tests/test_grade_mapping.py"])["windows"] is False


@pytest.mark.parametrize("base", ["", "0000000000000000000000000000000000000000", "not-a-commit"])
def test_an_unknown_base_runs_every_leg(base: str) -> None:
    assert changes.changed_paths(base, "HEAD") is None
