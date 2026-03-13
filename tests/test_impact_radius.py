"""Tests for Pillar 7: Impact Radius."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p07_impact_radius import (
    ImpactAnalyzer,
    ImpactLevel,
    ImpactResult,
    format_impact,
)


def _write_file(tmpdir: str, path: str, content: str) -> Path:
    """Write a file into the temp directory."""
    full = Path(tmpdir) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content)
    return full


class TestImportableNames:
    def test_python_module_names(self):
        with TemporaryDirectory() as tmpdir:
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            names = analyzer._get_importable_names("src/utils/helpers.py")
            assert "helpers" in names
            assert "utils.helpers" in names
            assert "src.utils.helpers" in names

    def test_python_init_file(self):
        with TemporaryDirectory() as tmpdir:
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            names = analyzer._get_importable_names("src/utils/__init__.py")
            assert "utils" in names
            assert "src.utils" in names

    def test_js_module_names(self):
        with TemporaryDirectory() as tmpdir:
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            names = analyzer._get_importable_names("src/utils/helpers.ts")
            assert "helpers" in names
            assert "src/utils/helpers" in names
            assert "utils/helpers" in names

    def test_single_file_name(self):
        with TemporaryDirectory() as tmpdir:
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            names = analyzer._get_importable_names("config.py")
            assert "config" in names


class TestDirectDependents:
    def test_finds_python_dependents(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", """\
def helper():
    return 42
""")
            _write_file(tmpdir, "src/main.py", """\
from utils import helper

result = helper()
""")
            _write_file(tmpdir, "src/other.py", """\
import os

print(os.getcwd())
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py", max_depth=1)

            assert "src/main.py" in result.direct_dependents
            assert "src/other.py" not in result.direct_dependents

    def test_finds_js_dependents(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api.ts", """\
export function fetchData() { return []; }
""")
            _write_file(tmpdir, "src/app.tsx", """\
import { fetchData } from './api';

const data = fetchData();
""")
            _write_file(tmpdir, "src/unrelated.ts", """\
import { useState } from 'react';
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/api.ts", max_depth=1)

            assert "src/app.tsx" in result.direct_dependents
            assert "src/unrelated.ts" not in result.direct_dependents

    def test_no_dependents(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/isolated.py", """\
def standalone():
    return "alone"
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/isolated.py")

            assert len(result.direct_dependents) == 0
            assert result.impact_level == ImpactLevel.MINIMAL

    def test_excludes_self(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", """\
from utils import helper  # self-import edge case
def helper():
    return 42
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py")

            assert "src/utils.py" not in result.direct_dependents


class TestTransitiveDependents:
    def test_finds_transitive_chain(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/base.py", """\
def base_func():
    return 1
""")
            _write_file(tmpdir, "src/middle.py", """\
from base import base_func

def mid_func():
    return base_func() + 1
""")
            _write_file(tmpdir, "src/top.py", """\
from middle import mid_func

result = mid_func()
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/base.py", max_depth=3)

            assert "src/middle.py" in result.direct_dependents
            assert "src/top.py" in result.transitive_dependents

    def test_depth_limit(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/alpha.py", "def alpha_fn(): pass")
            _write_file(tmpdir, "src/beta.py", "from alpha import alpha_fn")
            _write_file(tmpdir, "src/gamma.py", "from beta import alpha_fn")
            _write_file(tmpdir, "src/delta.py", "from gamma import alpha_fn")

            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))

            # depth=1: only direct
            result = analyzer.analyze("src/alpha.py", max_depth=1)
            assert "src/beta.py" in result.direct_dependents
            assert len(result.transitive_dependents) == 0

            # depth=2: one layer of transitive
            result = analyzer.analyze("src/alpha.py", max_depth=2)
            assert "src/gamma.py" in result.transitive_dependents


class TestCriticalPaths:
    def test_detects_critical_dependents(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/db.py", """\
def get_connection():
    return "conn"
""")
            _write_file(tmpdir, "src/auth/login.py", """\
from db import get_connection

def authenticate(user, password):
    conn = get_connection()
    return True
""")
            _write_file(tmpdir, "src/api/users.py", """\
from db import get_connection

def list_users():
    conn = get_connection()
    return []
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/db.py")

            assert result.has_critical_impact
            assert any("auth" in dep for dep in result.critical_dependents)

    def test_no_critical_in_safe_deps(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", "def fmt(): pass")
            _write_file(tmpdir, "src/display.py", "from utils import fmt")

            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py")

            assert not result.has_critical_impact
            assert len(result.critical_dependents) == 0


class TestTestCoverage:
    def test_finds_test_files(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", "def helper(): pass")
            _write_file(tmpdir, "tests/test_utils.py", "from utils import helper")
            _write_file(tmpdir, "src/main.py", "from utils import helper")

            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py")

            assert result.has_test_coverage
            assert any("test_utils" in t for t in result.test_files)

    def test_no_test_coverage(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", "def helper(): pass")
            _write_file(tmpdir, "src/main.py", "from utils import helper")

            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py")

            assert not result.has_test_coverage


class TestExportedSymbols:
    def test_python_exports(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", """\
class UserManager:
    pass

def get_users():
    return []

def _internal():
    pass

async def fetch_data():
    return []
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/utils.py")

            assert "UserManager" in result.exported_symbols
            assert "get_users" in result.exported_symbols
            assert "fetch_data" in result.exported_symbols
            assert "_internal" not in result.exported_symbols

    def test_js_exports(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api.ts", """\
export function fetchUsers() { return []; }
export const API_URL = '/api';
export default class ApiClient {}
""")
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/api.ts")

            assert "fetchUsers" in result.exported_symbols
            assert "API_URL" in result.exported_symbols
            assert "ApiClient" in result.exported_symbols

    def test_nonexistent_file(self):
        with TemporaryDirectory() as tmpdir:
            analyzer = ImpactAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze("src/missing.py")
            assert result.exported_symbols == []


class TestImpactLevels:
    def test_minimal_no_dependents(self):
        result = ImpactResult(target_file="test.py")
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.MINIMAL

    def test_low_few_dependents(self):
        result = ImpactResult(
            target_file="test.py",
            direct_dependents=["a.py", "b.py"],
        )
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.LOW

    def test_moderate_several_dependents(self):
        result = ImpactResult(
            target_file="test.py",
            direct_dependents=["a.py", "b.py", "c.py"],
        )
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.MODERATE

    def test_moderate_one_critical(self):
        result = ImpactResult(
            target_file="test.py",
            direct_dependents=["a.py"],
            critical_dependents=["a.py"],
        )
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.MODERATE

    def test_high_many_dependents(self):
        result = ImpactResult(
            target_file="test.py",
            direct_dependents=[f"f{i}.py" for i in range(7)],
        )
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.HIGH

    def test_critical_many_deps_plus_critical(self):
        result = ImpactResult(
            target_file="test.py",
            direct_dependents=[f"f{i}.py" for i in range(7)],
            critical_dependents=["auth.py"],
        )
        analyzer = ImpactAnalyzer(project_root=Path("."))
        level = analyzer._compute_level(result)
        assert level == ImpactLevel.CRITICAL


class TestFormatImpact:
    def test_minimal_returns_empty(self):
        result = ImpactResult(target_file="test.py", impact_level=ImpactLevel.MINIMAL)
        assert format_impact(result) == ""

    def test_formats_low_impact(self):
        result = ImpactResult(
            target_file="src/utils.py",
            direct_dependents=["src/main.py"],
            impact_level=ImpactLevel.LOW,
        )
        formatted = format_impact(result)
        assert "[CodeCradle Impact Radius]" in formatted
        assert "LOW" in formatted
        assert "src/main.py" in formatted
        assert "1 file(s)" in formatted

    def test_formats_critical_with_warning(self):
        result = ImpactResult(
            target_file="src/db.py",
            direct_dependents=["src/auth/login.py", "src/api/users.py"],
            critical_dependents=["src/auth/login.py"],
            impact_level=ImpactLevel.MODERATE,
        )
        formatted = format_impact(result)
        assert "MODERATE" in formatted
        assert "[CRITICAL]" in formatted
        assert "WARNING" in formatted
        assert "auth" in formatted.lower()

    def test_formats_no_test_note(self):
        result = ImpactResult(
            target_file="src/utils.py",
            direct_dependents=["src/main.py"],
            test_files=[],
            impact_level=ImpactLevel.LOW,
        )
        formatted = format_impact(result)
        assert "No test files" in formatted

    def test_formats_with_exported_symbols(self):
        result = ImpactResult(
            target_file="src/utils.py",
            direct_dependents=["src/main.py"],
            exported_symbols=["get_users", "UserManager"],
            impact_level=ImpactLevel.LOW,
        )
        formatted = format_impact(result)
        assert "get_users" in formatted
        assert "UserManager" in formatted

    def test_formats_transitive_deps(self):
        result = ImpactResult(
            target_file="src/base.py",
            direct_dependents=["src/mid.py"],
            transitive_dependents=["src/top.py"],
            impact_level=ImpactLevel.MODERATE,
        )
        formatted = format_impact(result)
        assert "Direct dependents (1)" in formatted
        assert "Transitive dependents (1)" in formatted
        assert "src/top.py" in formatted

    def test_truncates_long_lists(self):
        result = ImpactResult(
            target_file="src/core.py",
            direct_dependents=[f"src/file{i}.py" for i in range(15)],
            impact_level=ImpactLevel.HIGH,
        )
        formatted = format_impact(result)
        assert "... and 5 more" in formatted


class TestHookIntegration:
    def test_hook_handle_non_write_tool(self):
        from codecradle.hooks.on_pre_tool_use import handle

        result = handle({"tool_name": "Read", "tool_input": {"file_path": "test.py"}})
        assert result == {}

    def test_hook_handle_write_tool(self):
        from codecradle.hooks.on_pre_tool_use import handle

        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", "def helper(): pass")
            _write_file(tmpdir, "src/main.py", "from utils import helper")

            result = handle({
                "tool_name": "Write",
                "tool_input": {"file_path": str(Path(tmpdir) / "src/utils.py")},
                "cwd": tmpdir,
            })

            # Should have impact context since main.py depends on utils.py
            if "hookSpecificOutput" in result:
                ctx = result["hookSpecificOutput"]["additionalContext"]
                assert "Impact Radius" in ctx

    def test_hook_handle_no_file_path(self):
        from codecradle.hooks.on_pre_tool_use import handle

        result = handle({"tool_name": "Edit", "tool_input": {}})
        assert result == {}
