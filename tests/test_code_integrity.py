"""Tests for Pillar 6: Code Integrity Analyzer."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p06_code_integrity import (
    CodeIntegrityAnalyzer,
    IntegrityResult,
    IntegritySeverity,
    format_integrity,
)


def _write_file(tmpdir: str, path: str, content: str) -> Path:
    """Write a file into the temp directory."""
    full = Path(tmpdir) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content)
    return full


class TestUnusedImports:
    def test_detects_unused_python_import(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/main.py", """
import os
import sys

def hello():
    print(sys.argv)
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/main.py"])

            unused = [f for f in result.findings if f.category == "unused_import"]
            names = [f.message for f in unused]
            assert any("os" in n for n in names)
            # sys IS used, should not appear
            assert not any("sys" in n and "unused" in n.lower() for n in names)

    def test_detects_unused_js_import(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/app.js", """
import React from 'react';
import { useState, useEffect } from 'react';

function App() {
    const [count, setCount] = useState(0);
    return <div>{count}</div>;
}
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/app.js"])

            unused = [f for f in result.findings if f.category == "unused_import"]
            names = " ".join(f.message for f in unused)
            # useEffect is not used
            assert "useEffect" in names

    def test_no_false_positive_on_used_imports(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", """
from pathlib import Path
from typing import Optional

def get_path() -> Optional[Path]:
    return Path.cwd()
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/utils.py"])

            unused = [f for f in result.findings if f.category == "unused_import"]
            assert len(unused) == 0

    def test_skips_annotations_import(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/module.py", """
from __future__ import annotations

def greet(name: str) -> str:
    return f"Hello, {name}"
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/module.py"])

            unused = [f for f in result.findings if f.category == "unused_import"]
            assert len(unused) == 0


class TestDeadFunctions:
    def test_detects_dead_function(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/utils.py", """
def used_function():
    return 42

def dead_function():
    return "never called"

result = used_function()
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/utils.py"])

            dead = [f for f in result.findings if f.category == "dead_function"]
            names = " ".join(f.message for f in dead)
            assert "dead_function" in names
            assert "used_function" not in names

    def test_skips_private_functions(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/internal.py", """
def _private_helper():
    return "internal"

def __dunder():
    return "magic"
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/internal.py"])

            dead = [f for f in result.findings if f.category == "dead_function"]
            assert len(dead) == 0

    def test_skips_test_functions(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "tests/test_auth.py", """
def test_login_works():
    assert True

def test_logout_works():
    assert True
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["tests/test_auth.py"])

            dead = [f for f in result.findings if f.category == "dead_function"]
            assert len(dead) == 0

    def test_skips_lifecycle_functions(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/app.py", """
def main():
    pass

def handle():
    pass

def render():
    pass
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/app.py"])

            dead = [f for f in result.findings if f.category == "dead_function"]
            # main, handle, render are in skip_names
            assert len(dead) == 0


class TestEmptyStubs:
    def test_detects_python_stub(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/service.py", """
def fetch_data():
    pass

def process_data(data):
    return data * 2
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/service.py"])

            stubs = [f for f in result.findings if f.category == "empty_stub"]
            assert any("fetch_data" in f.message for f in stubs)
            assert not any("process_data" in f.message for f in stubs)

    def test_detects_js_empty_body(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/handler.js", """
function handleClick() {}

function processData(data) { return data; }
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/handler.js"])

            stubs = [f for f in result.findings if f.category == "empty_stub"]
            assert any("handleClick" in f.message for f in stubs)

    def test_skips_private_stubs(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/internal.py", """
def _placeholder():
    pass
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/internal.py"])

            stubs = [f for f in result.findings if f.category == "empty_stub"]
            assert len(stubs) == 0


class TestFrontendBackendConnectivity:
    def test_detects_frontend_calling_missing_endpoint(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api/users.py", """
@app.get("/api/users")
def list_users():
    return []
""")
            _write_file(tmpdir, "src/frontend/dashboard.tsx", """
const data = await fetch("/api/users");
const orders = await fetch("/api/orders");
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files([
                "src/api/users.py",
                "src/frontend/dashboard.tsx",
            ])

            disconnects = [
                f for f in result.findings
                if f.category == "frontend_backend_disconnect"
            ]
            # /api/orders has no backend endpoint
            assert any("/api/orders" in f.message for f in disconnects)
            # /api/users should NOT be flagged
            assert not any("/api/users" in f.message for f in disconnects)

    def test_detects_orphan_endpoint(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api/admin.py", """
@app.get("/api/admin/stats")
def admin_stats():
    return {}

@app.get("/api/admin/users")
def admin_users():
    return []
""")
            _write_file(tmpdir, "src/frontend/admin.tsx", """
const stats = await fetch("/api/admin/stats");
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files([
                "src/api/admin.py",
                "src/frontend/admin.tsx",
            ])

            orphans = [f for f in result.findings if f.category == "orphan_endpoint"]
            # /api/admin/users has no frontend consumer
            assert any("/api/admin/users" in f.message for f in orphans)

    def test_matching_with_parameters(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api/items.py", """
@app.get("/api/items/{item_id}")
def get_item(item_id):
    return {}
""")
            _write_file(tmpdir, "src/frontend/item.tsx", """
const item = await fetch(`/api/items/${itemId}`);
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files([
                "src/api/items.py",
                "src/frontend/item.tsx",
            ])

            disconnects = [
                f for f in result.findings
                if f.category == "frontend_backend_disconnect"
            ]
            # Should match — /api/items/:param matches /api/items/:param
            assert len(disconnects) == 0

    def test_no_findings_when_only_backend(self):
        """If only backend files changed, don't flag orphan endpoints."""
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/api/users.py", """
@app.get("/api/users")
def list_users():
    return []
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_changed_files(["src/api/users.py"])

            orphans = [f for f in result.findings if f.category == "orphan_endpoint"]
            # No frontend files in scope — shouldn't flag orphan endpoints
            assert len(orphans) == 0


class TestEndpointNormalization:
    def test_normalize_path_params(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert analyzer._normalize_endpoint("/api/users/{id}") == "/api/users/:param"
        assert analyzer._normalize_endpoint("/api/items/${itemId}") == "/api/items/:param"

    def test_normalize_trailing_slash(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert analyzer._normalize_endpoint("/api/users/") == "/api/users"

    def test_normalize_query_string(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert analyzer._normalize_endpoint("/api/search?q=test") == "/api/search"


class TestPathMatching:
    def test_exact_match(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert analyzer._paths_match("/api/users", "/api/users")

    def test_param_match(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert analyzer._paths_match("/api/users/:param", "/api/users/:param")

    def test_different_paths_no_match(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert not analyzer._paths_match("/api/users", "/api/orders")

    def test_different_length_no_match(self):
        analyzer = CodeIntegrityAnalyzer(project_root=Path("."))
        assert not analyzer._paths_match("/api/users", "/api/users/active")


class TestIntegrityResult:
    def test_has_issues_with_errors(self):
        result = IntegrityResult(
            findings=[
                IntegrityResult.__dataclass_fields__  # Doesn't matter, testing with proper finding
            ],
        )
        # Create proper result
        from codecradle.pillars.p06_code_integrity import IntegrityFinding

        result = IntegrityResult(
            findings=[
                IntegrityFinding(
                    severity=IntegritySeverity.ERROR,
                    category="frontend_backend_disconnect",
                    message="test",
                ),
            ],
        )
        assert result.has_issues

    def test_no_issues_with_only_warnings(self):
        from codecradle.pillars.p06_code_integrity import IntegrityFinding

        result = IntegrityResult(
            findings=[
                IntegrityFinding(
                    severity=IntegritySeverity.WARNING,
                    category="dead_function",
                    message="test",
                ),
            ],
        )
        assert not result.has_issues

    def test_empty_result(self):
        result = IntegrityResult()
        assert not result.has_issues
        assert result.total_issues == 0


class TestFormatIntegrity:
    def test_empty_findings_returns_empty(self):
        result = IntegrityResult()
        assert format_integrity(result) == ""

    def test_formats_warnings(self):
        from codecradle.pillars.p06_code_integrity import IntegrityFinding

        result = IntegrityResult(
            findings=[
                IntegrityFinding(
                    severity=IntegritySeverity.WARNING,
                    category="dead_function",
                    message="Function 'old_handler' is defined but never referenced",
                    file_path="src/handlers.py",
                    line_number=42,
                ),
            ],
            files_analyzed=3,
        )
        formatted = format_integrity(result)
        assert "[CodeCradle Code Integrity]" in formatted
        assert "old_handler" in formatted
        assert "src/handlers.py:42" in formatted

    def test_formats_errors(self):
        from codecradle.pillars.p06_code_integrity import IntegrityFinding

        result = IntegrityResult(
            findings=[
                IntegrityFinding(
                    severity=IntegritySeverity.ERROR,
                    category="frontend_backend_disconnect",
                    message="Frontend calls '/api/orders' but no matching backend endpoint",
                    file_path="src/frontend/app.tsx",
                ),
            ],
            files_analyzed=2,
        )
        formatted = format_integrity(result)
        assert "ERROR" in formatted
        assert "/api/orders" in formatted


class TestFullAnalysis:
    def test_analyzes_directory(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "src/main.py", """
import os

def unused_fn():
    return 42
""")
            _write_file(tmpdir, "src/utils.py", """
def helper():
    pass
""")
            analyzer = CodeIntegrityAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_full()

            assert result.files_analyzed == 2
            assert result.scan_scope == "full"
            assert result.total_issues > 0
