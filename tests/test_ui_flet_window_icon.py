"""DSYNC-129: every DistrictSync window carries the myBlueprint mark, set in ONE place.

The first-run machine-setup window set only its title and size, so a fresh machine-wide install showed Flet's default
title-bar and taskbar icon there while the main window showed the mark. ``components.brand_window`` is now the one
setter; these tests pin what it sets and that every ``ft.run`` page function calls it.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui_flet import components
from src.utils import paths

_UI = Path(__file__).resolve().parents[1] / "src" / "ui_flet"


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _calls_brand_window(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Name) and f.id == "brand_window") or (
                isinstance(f, ast.Attribute) and f.attr == "brand_window"
            ):
                return True
    return False


def _function(tree: ast.AST, name: str) -> ast.AST:
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == name]
    assert len(found) == 1, f"expected one function {name!r}, found {len(found)}"
    return found[0]


def _ft_run_targets() -> list[tuple[str, ast.AST]]:
    """Every page function handed to ``ft.run`` under src/ui_flet, resolved to its definition."""
    targets: list[tuple[str, ast.AST]] = []
    for path in sorted(_UI.rglob("*.py")):
        tree = _tree(path)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "ft"
            ):
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Name):
                targets.append((f"{path.name}:{arg.id}", _function(tree, arg.id)))
            elif isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name):
                module = _tree(_UI / f"{arg.value.id}.py")
                targets.append((f"{arg.value.id}.py:{arg.attr}", _function(module, arg.attr)))
            else:  # pragma: no cover - a new call shape must be taught to this test, not skipped
                pytest.fail(f"{path.name}: ft.run with an argument this test cannot resolve")
    return targets


def test_brand_window_sets_the_myblueprint_mark():
    page = SimpleNamespace(window=SimpleNamespace(icon=None))
    components.brand_window(page)  # type: ignore[arg-type]
    assert page.window.icon == str(paths.window_icon_path())
    assert page.window.icon.endswith("myblueprint.ico")


def test_brand_window_never_raises():
    class _NoIcon:
        def __setattr__(self, name, value):
            raise RuntimeError("no native window")

    components.brand_window(SimpleNamespace(window=_NoIcon()))  # type: ignore[arg-type]


def test_every_window_calls_brand_window():
    targets = _ft_run_targets()
    names = {name for name, _ in targets}
    # Positive twin: the walk finds the shell and the three pre-shell windows (a walk that found none would pass).
    assert {
        "shell.py:main",
        "machine_setup_window.py:_page",
        "grant_window.py:_page",
        "launcher.py:_err",
    } <= names, names
    missing = [name for name, fn in targets if not _calls_brand_window(fn)]
    assert not missing, f"windows without the myBlueprint mark: {missing}"


def test_only_brand_window_sets_the_window_icon():
    setters = []
    for path in sorted(_UI.rglob("*.py")):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and target.attr == "icon"
                        and isinstance(target.value, ast.Attribute)
                        and target.value.attr == "window"
                    ):
                        setters.append(path.name)
    assert setters == ["components.py"], setters
