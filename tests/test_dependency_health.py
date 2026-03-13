"""Tests for Pillar 12: Dependency Health Monitor."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p12_dependency_health import (
    DepHealthResult,
    DepIssue,
    DepIssueCategory,
    DepIssueSeverity,
    DependencyHealthAnalyzer,
    format_dep_health,
)


def _write_file(tmpdir: str, path: str, content: str) -> Path:
    full = Path(tmpdir) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content)
    return full


# --- Requirements.txt tests ---


class TestRequirementsTxt:
    def test_detects_unpinned_dependency(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
requests
flask>=2.0
django==4.2.0
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            assert result.total_deps == 3
            unpinned = [i for i in result.issues if i.category == DepIssueCategory.PINNING]
            assert any("requests" in i.package for i in unpinned)

    def test_detects_vulnerable_package(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
pyyaml==5.1
requests==2.28.0
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            vulns = [i for i in result.issues if i.category == DepIssueCategory.VULNERABILITY]
            assert any("pyyaml" in i.package for i in vulns)
            assert any("requests" in i.package for i in vulns)

    def test_detects_deprecated_package(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
nose==1.3.7
mock==4.0.3
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            abandoned = [i for i in result.issues if i.category == DepIssueCategory.ABANDONED]
            assert any("nose" in i.package for i in abandoned)
            assert any("mock" in i.package for i in abandoned)

    def test_safe_deps_no_issues(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
requests==2.31.0
flask==3.0.0
pydantic==2.5.0
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            vulns = [i for i in result.issues if i.category == DepIssueCategory.VULNERABILITY]
            assert len(vulns) == 0
            assert result.pinned_deps == 3

    def test_skips_comments_and_blank_lines(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
# Core dependencies
requests==2.31.0

# Dev tools
-e .
pytest>=7.0
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            assert result.total_deps == 2  # requests and pytest only

    def test_handles_environment_markers(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
requests==2.31.0 ; python_version >= "3.8"
colorama==0.4.6 ; sys_platform == "win32"
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            assert result.total_deps == 2

    def test_pinning_detection(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
exact==1.0.0
compatible~=1.4.0
minimum>=1.0
unpinned
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("requirements.txt")

            assert result.total_deps == 4
            assert result.pinned_deps == 2  # exact and compatible


# --- pyproject.toml tests ---


class TestPyprojectToml:
    def test_extracts_deps(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "pyproject.toml", """\
[project]
name = "myapp"
dependencies = [
    "requests>=2.28.0",
    "flask>=3.0",
    "pydantic>=2.0",
]
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("pyproject.toml")

            assert result.total_deps == 3

    def test_detects_vulnerable_dep(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "pyproject.toml", """\
[project]
dependencies = [
    "pyyaml>=3.0",
]
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("pyproject.toml")

            vulns = [i for i in result.issues if i.category == DepIssueCategory.VULNERABILITY]
            assert any("pyyaml" in i.package for i in vulns)


# --- package.json tests ---


class TestPackageJson:
    def test_detects_wildcard_version(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "react": "^18.2.0",
        "lodash": "*"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            pinning = [i for i in result.issues if i.category == DepIssueCategory.PINNING]
            assert any("lodash" in i.package for i in pinning)

    def test_detects_vulnerable_node_package(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "lodash": "4.17.15",
        "axios": "^0.21.0"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            vulns = [i for i in result.issues if i.category == DepIssueCategory.VULNERABILITY]
            assert any("lodash" in i.package for i in vulns)
            assert any("axios" in i.package for i in vulns)

    def test_detects_deprecated_node_package(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "moment": "^2.29.0",
        "request": "^2.88.0"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            abandoned = [i for i in result.issues if i.category == DepIssueCategory.ABANDONED]
            assert any("moment" in i.package for i in abandoned)
            assert any("request" in i.package for i in abandoned)

    def test_detects_duplicate_deps(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "lodash": "^4.17.21",
        "express": "^4.18.2"
    },
    "devDependencies": {
        "lodash": "^4.17.21",
        "jest": "^29.0.0"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            dupes = [i for i in result.issues if i.category == DepIssueCategory.DUPLICATE]
            assert any("lodash" in i.package for i in dupes)

    def test_safe_node_deps(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "react": "^18.2.0",
        "next": "^14.0.0"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            vulns = [i for i in result.issues if i.category == DepIssueCategory.VULNERABILITY]
            assert len(vulns) == 0

    def test_node_pinning_detection(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", """\
{
    "dependencies": {
        "exact": "1.2.3",
        "caret": "^1.2.3",
        "tilde": "~1.2.3",
        "range": ">=1.0.0",
        "star": "*",
        "latest": "latest"
    }
}
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            assert result.total_deps == 6
            assert result.pinned_deps == 3  # exact, caret, tilde

    def test_handles_invalid_json(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "package.json", "{ invalid json }")

            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("package.json")

            assert result.total_deps == 0
            assert len(result.issues) == 0


# --- go.mod tests ---


class TestGoMod:
    def test_detects_replace_directive(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "go.mod", """\
module example.com/myapp

go 1.21

require (
    github.com/gin-gonic/gin v1.9.1
    github.com/lib/pq v1.10.9
)

replace github.com/lib/pq => ../local-pq
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("go.mod")

            assert result.total_deps == 2
            assert result.pinned_deps == 2  # Go modules are always pinned
            infos = [i for i in result.issues if i.severity == DepIssueSeverity.INFO]
            assert any("replace" in i.message.lower() for i in infos)


# --- Cargo.toml tests ---


class TestCargoToml:
    def test_detects_wildcard_version(self):
        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "Cargo.toml", """\
[package]
name = "myapp"

[dependencies]
serde = "1.0"
tokio = "*"
""")
            analyzer = DependencyHealthAnalyzer(project_root=Path(tmpdir))
            result = analyzer.analyze_file("Cargo.toml")

            assert result.total_deps == 2
            pinning = [i for i in result.issues if i.category == DepIssueCategory.PINNING]
            assert any("tokio" in i.package for i in pinning)


# --- Version comparison tests ---


class TestVersionComparison:
    def test_below_returns_true(self):
        analyzer = DependencyHealthAnalyzer(project_root=Path("."))
        assert analyzer._version_below("4.17.15", "4.17.21")
        assert analyzer._version_below("1.0.0", "2.0.0")
        assert analyzer._version_below("0.21.0", "1.6.0")

    def test_below_returns_false(self):
        analyzer = DependencyHealthAnalyzer(project_root=Path("."))
        assert not analyzer._version_below("4.17.21", "4.17.21")
        assert not analyzer._version_below("5.0.0", "4.17.21")
        assert not analyzer._version_below("2.31.0", "2.31.0")

    def test_handles_partial_versions(self):
        analyzer = DependencyHealthAnalyzer(project_root=Path("."))
        assert analyzer._version_below("3.0", "5.4")
        assert not analyzer._version_below("5.4", "3.0")

    def test_handles_invalid_versions(self):
        analyzer = DependencyHealthAnalyzer(project_root=Path("."))
        assert not analyzer._version_below("abc", "1.0.0")
        assert not analyzer._version_below("", "1.0.0")


# --- DepHealthResult properties ---


class TestDepHealthResult:
    def test_has_errors(self):
        result = DepHealthResult(
            manifest_file="test",
            manifest_type="python",
            issues=[
                DepIssue(
                    severity=DepIssueSeverity.ERROR,
                    category=DepIssueCategory.VULNERABILITY,
                    package="bad",
                    message="vuln",
                ),
            ],
        )
        assert result.has_errors
        assert result.has_issues

    def test_no_errors(self):
        result = DepHealthResult(
            manifest_file="test",
            manifest_type="python",
            issues=[
                DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.PINNING,
                    package="loose",
                    message="not pinned",
                ),
            ],
        )
        assert not result.has_errors
        assert result.has_warnings
        assert result.has_issues

    def test_empty_result(self):
        result = DepHealthResult(manifest_file="test", manifest_type="python")
        assert not result.has_errors
        assert not result.has_warnings
        assert not result.has_issues
        assert result.pinning_ratio == 1.0

    def test_pinning_ratio(self):
        result = DepHealthResult(
            manifest_file="test",
            manifest_type="python",
            total_deps=10,
            pinned_deps=3,
        )
        assert result.pinning_ratio == 0.3


# --- Formatting tests ---


class TestFormatDepHealth:
    def test_empty_issues_returns_empty(self):
        result = DepHealthResult(manifest_file="requirements.txt", manifest_type="python")
        assert format_dep_health(result) == ""

    def test_formats_errors(self):
        result = DepHealthResult(
            manifest_file="requirements.txt",
            manifest_type="python",
            total_deps=5,
            pinned_deps=3,
            issues=[
                DepIssue(
                    severity=DepIssueSeverity.ERROR,
                    category=DepIssueCategory.VULNERABILITY,
                    package="pyyaml",
                    message="'pyyaml' 5.1 has known vulnerability",
                    line_number=3,
                    suggestion="Upgrade to pyyaml>=5.4",
                ),
            ],
        )
        formatted = format_dep_health(result)
        assert "[CodeCradle Dependency Health]" in formatted
        assert "ERRORS" in formatted
        assert "pyyaml" in formatted
        assert "line 3" in formatted
        assert "Upgrade" in formatted

    def test_formats_warnings(self):
        result = DepHealthResult(
            manifest_file="package.json",
            manifest_type="node-package",
            total_deps=3,
            pinned_deps=1,
            issues=[
                DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.ABANDONED,
                    package="moment",
                    message="'moment' is deprecated/unmaintained",
                    suggestion="Use dayjs instead",
                ),
            ],
        )
        formatted = format_dep_health(result)
        assert "WARNINGS" in formatted
        assert "moment" in formatted
        assert "dayjs" in formatted

    def test_formats_low_pinning_note(self):
        result = DepHealthResult(
            manifest_file="requirements.txt",
            manifest_type="python",
            total_deps=10,
            pinned_deps=2,
            issues=[
                DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.PINNING,
                    package="test",
                    message="not pinned",
                ),
            ],
        )
        formatted = format_dep_health(result)
        assert "20%" in formatted
        assert "pinned" in formatted.lower()


# --- Hook integration tests ---


class TestHookIntegration:
    def test_hook_ignores_non_dep_file(self):
        from codecradle.hooks.on_post_tool_use import handle

        result = handle({
            "tool_name": "Write",
            "tool_input": {"file_path": "/tmp/src/main.py"},
        })
        assert result == {}

    def test_hook_ignores_non_write_tool(self):
        from codecradle.hooks.on_post_tool_use import handle

        result = handle({
            "tool_name": "Read",
            "tool_input": {"file_path": "/tmp/requirements.txt"},
        })
        assert result == {}

    def test_hook_processes_dep_file(self):
        from codecradle.hooks.on_post_tool_use import handle

        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
nose==1.3.7
pyyaml==5.1
""")
            result = handle({
                "tool_name": "Write",
                "tool_input": {"file_path": str(Path(tmpdir) / "requirements.txt")},
                "cwd": tmpdir,
            })

            assert "hookSpecificOutput" in result
            ctx = result["hookSpecificOutput"]["additionalContext"]
            assert "Dependency Health" in ctx

    def test_hook_no_output_for_clean_deps(self):
        from codecradle.hooks.on_post_tool_use import handle

        with TemporaryDirectory() as tmpdir:
            _write_file(tmpdir, "requirements.txt", """\
requests==2.31.0
flask==3.0.0
""")
            result = handle({
                "tool_name": "Edit",
                "tool_input": {"file_path": str(Path(tmpdir) / "requirements.txt")},
                "cwd": tmpdir,
            })

            # No issues, so no output
            assert "hookSpecificOutput" not in result

    def test_hook_handles_missing_file(self):
        from codecradle.hooks.on_post_tool_use import handle

        with TemporaryDirectory() as tmpdir:
            result = handle({
                "tool_name": "Write",
                "tool_input": {"file_path": str(Path(tmpdir) / "requirements.txt")},
                "cwd": tmpdir,
            })
            # Missing file produces no issues, no output
            assert result == {} or "hookSpecificOutput" not in result
