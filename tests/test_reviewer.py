"""Tests for Pillar 3: Reviewer."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.bank.models import Practice, PracticeCategory, PracticeSeverity
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p03_reviewer import (
    ReviewFinding,
    ReviewResult,
    ReviewSeverity,
    Reviewer,
    format_review,
)
from codecradle.pillars.p09_confidence import ChangeProfile, ConfidenceScore, RiskLevel


def _make_store(tmpdir: str) -> PracticeStore:
    """Create a PracticeStore with sample practices for review testing."""
    store = PracticeStore(Path(tmpdir))

    store.save(Practice(
        id="sec-sql",
        category=PracticeCategory.SECURITY,
        title="Use parameterized queries",
        practice="Never use string formatting in SQL queries",
        why="Prevents SQL injection",
        anti_pattern="f-string in query, string concatenation in query",
        context_triggers=["sql", "query", "database"],
        severity=PracticeSeverity.CRITICAL,
    ))

    store.save(Practice(
        id="sec-secrets",
        category=PracticeCategory.SECURITY,
        title="No hardcoded secrets",
        practice="Load secrets from environment variables",
        why="Prevents credential exposure",
        anti_pattern="password =, secret =, api_key =",
        context_triggers=["secret", "password", "api_key"],
        severity=PracticeSeverity.CRITICAL,
    ))

    store.save(Practice(
        id="test-regression",
        category=PracticeCategory.TESTING,
        title="Write regression tests for bugfixes",
        practice="Reproduce the bug in a test before fixing",
        why="Prevents regression",
        context_triggers=["bug", "fix"],
        severity=PracticeSeverity.RECOMMENDED,
    ))

    return store


class TestReviewResult:
    def test_no_findings_passes(self):
        result = ReviewResult()
        assert result.passed
        assert not result.should_block

    def test_blocker_fails(self):
        result = ReviewResult(
            findings=[
                ReviewFinding(
                    severity=ReviewSeverity.BLOCKER,
                    category="security",
                    message="Hardcoded secret found",
                ),
            ],
        )
        assert not result.passed
        assert result.should_block

    def test_warning_passes(self):
        result = ReviewResult(
            findings=[
                ReviewFinding(
                    severity=ReviewSeverity.WARNING,
                    category="testing",
                    message="No tests for changed files",
                ),
            ],
        )
        assert result.passed
        assert not result.should_block

    def test_mixed_findings(self):
        result = ReviewResult(
            findings=[
                ReviewFinding(severity=ReviewSeverity.BLOCKER, category="sec", message="Bad"),
                ReviewFinding(severity=ReviewSeverity.WARNING, category="test", message="Meh"),
                ReviewFinding(severity=ReviewSeverity.SUGGESTION, category="style", message="Nice"),
            ],
        )
        assert len(result.blockers) == 1
        assert len(result.warnings) == 1
        assert len(result.suggestions) == 1
        assert result.should_block


class TestTestCoverageCheck:
    def test_source_without_tests_warns(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            # Simulate a change profile with source files but no test files
            profile = ChangeProfile(
                changed_files=["src/auth/login.py", "src/api/users.py"],
                new_files=[],
            )

            findings = reviewer._check_test_coverage(profile)
            assert len(findings) > 0
            assert findings[0].severity == ReviewSeverity.WARNING
            assert "test" in findings[0].message.lower()

    def test_source_with_tests_no_warning(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/auth/login.py", "tests/test_login.py"],
            )

            findings = reviewer._check_test_coverage(profile)
            # Should not warn because test_login.py covers login.py
            assert len(findings) == 0

    def test_non_source_files_ignored(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["README.md", "config.json"],
            )

            findings = reviewer._check_test_coverage(profile)
            assert len(findings) == 0


class TestCompletenessCheck:
    def test_todo_in_diff_warns(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/utils.py"],
                diff_content="+ # TODO: implement error handling\n+ pass",
            )

            findings = reviewer._check_completeness(profile)
            assert any("TODO" in f.message for f in findings)

    def test_empty_except_warns(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/handler.py"],
                diff_content="+    except Exception:\n+        pass",
            )

            findings = reviewer._check_completeness(profile)
            assert any("except" in f.message.lower() or "catch" in f.message.lower() for f in findings)

    def test_hardcoded_secret_blocks(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/config.py"],
                diff_content='+API_KEY = "sk-1234567890abcdef"',
            )

            findings = reviewer._check_completeness(profile)
            blockers = [f for f in findings if f.severity == ReviewSeverity.BLOCKER]
            assert len(blockers) > 0
            assert any("secret" in f.message.lower() or "api_key" in f.message.lower() for f in blockers)


class TestSecurityPatterns:
    def test_sql_injection_blocks(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/db.py"],
                diff_content='+    cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")',
            )

            findings = reviewer._check_security_patterns(profile)
            blockers = [f for f in findings if f.severity == ReviewSeverity.BLOCKER]
            assert len(blockers) > 0
            assert any("sql injection" in f.message.lower() for f in blockers)

    def test_eval_blocks(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/utils.py"],
                diff_content='+    result = eval(user_input)',
            )

            findings = reviewer._check_security_patterns(profile)
            blockers = [f for f in findings if f.severity == ReviewSeverity.BLOCKER]
            assert len(blockers) > 0
            assert any("eval" in f.message.lower() for f in blockers)

    def test_innerhtml_warns(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/components/render.tsx"],
                diff_content='+    element.innerHTML = userContent;',
            )

            findings = reviewer._check_security_patterns(profile)
            warnings = [f for f in findings if f.severity == ReviewSeverity.WARNING]
            assert any("innerHTML" in f.message for f in warnings)

    def test_safe_code_no_findings(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/utils.py"],
                diff_content='+    result = calculate_total(items)',
            )

            findings = reviewer._check_security_patterns(profile)
            assert len(findings) == 0


class TestCriticalPracticeCheck:
    def test_anti_pattern_detected_as_blocker(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            profile = ChangeProfile(
                changed_files=["src/db.py"],
                diff_content='+    db.execute(f"SELECT * FROM users WHERE name = {name}")\n'
                             '+ # f-string in query',
            )

            findings = reviewer._check_critical_practices(profile)
            # Should detect "f-string in query" anti-pattern from sec-sql practice
            blocker_found = any(
                f.severity == ReviewSeverity.BLOCKER and f.practice_id == "sec-sql"
                for f in findings
            )
            assert blocker_found


class TestFormatReview:
    def test_format_no_findings(self):
        result = ReviewResult(
            confidence=ConfidenceScore(score=0.9, risk_level=RiskLevel.LOW),
            change_profile=ChangeProfile(changed_files=["src/utils.py"]),
            review_depth="light",
        )
        formatted = format_review(result)
        assert "All checks passed" in formatted

    def test_format_with_blockers(self):
        result = ReviewResult(
            findings=[
                ReviewFinding(
                    severity=ReviewSeverity.BLOCKER,
                    category="security",
                    message="SQL injection risk detected",
                ),
            ],
            confidence=ConfidenceScore(score=0.3, risk_level=RiskLevel.HIGH),
            change_profile=ChangeProfile(changed_files=["src/db.py"]),
            review_depth="deep",
        )
        formatted = format_review(result)
        assert "BLOCKER" in formatted
        assert "SQL injection" in formatted
        assert "address" in formatted.lower()

    def test_format_with_warnings_and_suggestions(self):
        result = ReviewResult(
            findings=[
                ReviewFinding(severity=ReviewSeverity.WARNING, category="testing", message="No tests"),
                ReviewFinding(severity=ReviewSeverity.SUGGESTION, category="style", message="Consider renaming"),
            ],
            confidence=ConfidenceScore(score=0.6, risk_level=RiskLevel.MEDIUM),
            change_profile=ChangeProfile(changed_files=["src/api.py"]),
            review_depth="standard",
        )
        formatted = format_review(result)
        assert "WARNING" in formatted
        assert "SUGGESTION" in formatted
        assert "No tests" in formatted


class TestFileClassification:
    def test_source_files(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            assert reviewer._is_source_file("src/main.py")
            assert reviewer._is_source_file("app/index.tsx")
            assert reviewer._is_source_file("lib/utils.go")
            assert not reviewer._is_source_file("README.md")
            assert not reviewer._is_source_file("config.json")

    def test_test_files(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            reviewer = Reviewer(store=store, project_root=Path(tmpdir))

            assert reviewer._is_test_file("tests/test_auth.py")
            assert reviewer._is_test_file("src/auth.test.ts")
            assert reviewer._is_test_file("__tests__/utils.spec.js")
            assert not reviewer._is_test_file("src/auth.py")
            assert not reviewer._is_test_file("src/utils.py")
