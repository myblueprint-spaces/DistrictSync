"""The local-first gates (DSYNC-132): scripts/dev.py, the Makefile wrappers and the tracked hooks.

CI runs only a fast gate on a pull request; the full suite runs on the developer's machine
through these. So a hook that silently stopped calling the full check, or a selector that
mapped a change to no tests, would quietly remove the main line of defence.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_dev() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_script", REPO_ROOT / "scripts" / "dev.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dev = _load_dev()


@pytest.fixture
def fake_tests(tmp_path: Path) -> Path:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_contract.py").write_text("def test_x(): pass\n", encoding="utf-8")
    (tests / "test_config.py").write_text("def test_x(): pass\n", encoding="utf-8")
    (tests / "test_loader.py").write_text("from src.etl.loader import DataLoader\n", encoding="utf-8")
    (tests / "test_uses_parent.py").write_text("from src.etl import loader, extractor\n", encoding="utf-8")
    (tests / "test_unrelated.py").write_text("import src.etl.loaderx\n", encoding="utf-8")
    (tests / "test_doc.py").write_text('DOC = "docs/developer/release.md"\n', encoding="utf-8")
    (tests / "test_golden.py").write_text(
        "import pytest\n\n@pytest.mark.regression\ndef test_g(): pass\n", encoding="utf-8"
    )
    return tests


def test_gate_is_contract_config_and_every_golden_marked_file(fake_tests: Path) -> None:
    gate = dev.gate_tests(fake_tests)
    assert {"tests/test_contract.py", "tests/test_config.py", "tests/test_golden.py"} <= set(gate)
    assert "tests/test_loader.py" not in gate


def test_the_real_gate_carries_the_contract_and_a_golden_file() -> None:
    gate = dev.gate_tests()
    assert "tests/test_contract.py" in gate
    assert "tests/test_regression_sd74.py" in gate
    assert all((REPO_ROOT / f).is_file() for f in gate)


def test_a_src_module_maps_to_its_importers_only(fake_tests: Path) -> None:
    tests, broad = dev.select_for_changes(["src/etl/loader.py"], fake_tests)
    assert not broad
    assert "tests/test_loader.py" in tests  # dotted import
    assert "tests/test_uses_parent.py" in tests  # from-package import
    assert "tests/test_unrelated.py" not in tests  # a longer name is not a match
    assert "tests/test_contract.py" in tests  # product code always adds the gate


def test_a_doc_maps_to_the_tests_that_name_it(fake_tests: Path) -> None:
    tests, broad = dev.select_for_changes(["docs/developer/release.md"], fake_tests)
    assert tests == ["tests/test_doc.py"]
    assert not broad


def test_a_changed_test_file_selects_itself(fake_tests: Path) -> None:
    tests, _ = dev.select_for_changes(["tests/test_doc.py"], fake_tests)
    assert tests == ["tests/test_doc.py"]


@pytest.mark.parametrize("rel", sorted(dev.BROAD_FILES))
def test_a_shared_file_is_flagged_broad(fake_tests: Path, rel: str) -> None:
    tests, broad = dev.select_for_changes([rel], fake_tests)
    assert broad
    assert "tests/test_contract.py" in tests


def test_check_full_runs_every_gate_ci_enforces() -> None:
    """check-full is what the pre-push hook runs; it must carry each CI-enforced check."""
    src = (REPO_ROOT / "scripts" / "dev.py").read_text(encoding="utf-8")
    body = src[src.index("def cmd_check_full") : src.index("def main")]
    for needle in ("check_no_emails.py", '"ruff", "check"', '"format", "--check"', '"mypy"', '"bandit"', "FULL_PYTEST"):
        assert needle in body, needle
    assert '"-c", "pyproject.toml"' in body  # bandit false-fails without it (CLAUDE.md)
    assert "--cov-fail-under=80" in dev.FULL_PYTEST


def test_makefile_targets_wrap_the_script() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    for target in ("setup", "check", "check-full"):
        assert re.search(rf"^{re.escape(target)}:\n\tpython scripts/dev.py {re.escape(target)}$", makefile, re.M), (
            target
        )


def test_setup_points_git_at_the_tracked_hooks_relatively() -> None:
    """An absolute hooksPath is what left fresh clones with no hooks."""
    assert dev.HOOKS_PATH == ".githooks"
    assert (REPO_ROOT / dev.HOOKS_PATH / "pre-commit").is_file()


def test_pre_push_runs_check_full_and_documents_the_skip() -> None:
    hook = (REPO_ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    assert "scripts/dev.py check-full" in hook
    assert "DISTRICTSYNC_SKIP_PREPUSH" in hook
    guide = (REPO_ROOT / "docs" / "developer" / "local-checks.md").read_text(encoding="utf-8")
    assert "DISTRICTSYNC_SKIP_PREPUSH=1" in guide


def test_pre_commit_runs_ruff_on_staged_files() -> None:
    hook = (REPO_ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    assert "git diff --cached --name-only" in hook
    assert "ruff check" in hook and "ruff format --check" in hook


@pytest.mark.parametrize("name", ["pre-commit", "pre-push"])
def test_hooks_are_tracked_executable(name: str) -> None:
    """A 100644 hook is silently skipped by git on Linux/macOS (DECISIONS 2026-09-02)."""
    out = dev._git("ls-files", "-s", f".githooks/{name}")
    assert out, f".githooks/{name} is not tracked"
    assert out[0].startswith("100755"), out[0]


def test_a_tests_helper_module_maps_to_its_importers(fake_tests: Path) -> None:
    """Review finding: `from tests._output_tree import ...` names neither the path nor the file name."""
    (fake_tests / "test_tree_user.py").write_text("from tests._output_tree import tree\n", encoding="utf-8")
    tests, broad = dev.select_for_changes(["tests/_output_tree.py"], fake_tests)
    assert "tests/test_tree_user.py" in tests
    assert not broad


def test_a_snapshot_fixture_runs_the_golden_tests(fake_tests: Path) -> None:
    tests, _ = dev.select_for_changes(["tests/snapshots/config/sd74myedbc_mapping.yaml"], fake_tests)
    assert "tests/test_golden.py" in tests


def test_a_src_file_nothing_names_is_flagged_broad_never_a_silent_green(fake_tests: Path) -> None:
    tests, broad = dev.select_for_changes(["src/etl/nobody_imports_me.py"], fake_tests)
    assert broad
    assert "tests/test_contract.py" in tests  # positive twin: the gate still runs


def test_a_doc_nothing_names_is_not_broad(fake_tests: Path) -> None:
    tests, broad = dev.select_for_changes(["docs/nobody.md"], fake_tests)
    assert (tests, broad) == ([], False)


def test_select_pr_is_the_gate_plus_the_mapped_tests_or_the_whole_suite(monkeypatch, capsys) -> None:
    monkeypatch.setattr(dev, "changed_files", lambda: ["docs/developer/release.md"])
    assert dev.main(["select", "pr"]) == 0
    out = capsys.readouterr().out.split()
    assert "tests/test_contract.py" in out  # the gate always runs on a PR
    assert "tests/test_installer_workflow.py" in out or "tests/test_release_version.py" in out  # mapped
    monkeypatch.setattr(dev, "changed_files", lambda: ["pyproject.toml"])
    assert dev.main(["select", "pr"]) == 0
    assert capsys.readouterr().out.split() == ["tests/"]


# --------------------------------------------------------------------------- #
# DSYNC-142: git exports GIT_DIR (and friends) to hooks. A test that runs git  #
# in a scratch folder under the pre-push hook then acts on the REAL repo; on   #
# 2026-12-15 it set core.bare=true and user.name=t in the shared .git/config.  #
# --------------------------------------------------------------------------- #
def test_pre_push_unsets_the_repo_local_git_variables_before_the_check() -> None:
    hook = (REPO_ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    unset_at = hook.find("unset $(git rev-parse --local-env-vars)")
    assert unset_at != -1, "pre-push must unset git's repo-local variables before running tests"
    assert unset_at < hook.find("scripts/dev.py check-full")


def test_dev_strips_the_repo_local_git_variables_from_its_checks() -> None:
    env = dev.check_env({"GIT_DIR": "/elsewhere/.git", "GIT_INDEX_FILE": "i", "PATH": "p", "GIT_EDITOR": "true"})
    assert "GIT_DIR" not in env and "GIT_INDEX_FILE" not in env
    # Twin: everything else passes through untouched, including git settings that are not repo-local.
    assert env["PATH"] == "p" and env["GIT_EDITOR"] == "true"


def test_the_suite_drops_GIT_DIR_at_import_however_it_is_started() -> None:
    """DSYNC-142: the conftest scrub is what protects a bare `pytest` run from inside a hook."""
    import os
    import subprocess
    import sys

    probe = "import os, tests.conftest; print('GIT_DIR' in os.environ, 'PATH' in os.environ)"
    env = {**os.environ, "GIT_DIR": str(REPO_ROOT / "no-such-repo" / ".git")}
    proc = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    # GIT_DIR gone; its twin PATH (not repo-local) kept.
    assert proc.stdout.split() == ["False", "True"]
