"""Tests for Pillar 5: Learning Engine."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.bank.models import Practice, PracticeCategory, PracticeSeverity
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p04_journey_tracker import (
    JourneyEntry,
    JourneyOutcome,
    JourneyStore,
)
from codecradle.pillars.p05_learning_engine import (
    FailurePattern,
    LearningEngine,
    LearningReport,
    format_learning_report,
)


def _setup_stores(tmpdir: str):
    """Create journey and practice stores for testing."""
    journey_store = JourneyStore(Path(tmpdir) / "journeys")
    practice_store = PracticeStore(Path(tmpdir) / "practices")
    return journey_store, practice_store


class TestPatternExtraction:
    def test_extracts_pattern_from_failures(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            # Create two failures with security findings
            j_store.start_journey(prompt="add login")
            j_store.complete_journey(
                "j-001",
                outcome=JourneyOutcome.FAILURE,
                files_changed=["src/auth.py"],
                review_findings=[
                    {"category": "security", "severity": "blocker", "message": "SQL injection risk"},
                ],
                blocker_count=1,
            )

            j_store.start_journey(prompt="add search")
            j_store.complete_journey(
                "j-002",
                outcome=JourneyOutcome.FAILURE,
                files_changed=["src/search.py"],
                review_findings=[
                    {"category": "security", "severity": "blocker", "message": "eval() usage"},
                ],
                blocker_count=1,
            )

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            assert len(report.patterns_found) > 0
            security_patterns = [p for p in report.patterns_found if p.category == "security"]
            assert len(security_patterns) == 1
            assert security_patterns[0].frequency == 2

    def test_no_patterns_on_success(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            j_store.start_journey(prompt="good change")
            j_store.complete_journey("j-001", outcome=JourneyOutcome.SUCCESS)

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            assert len(report.patterns_found) == 0
            assert report.total_failures == 0

    def test_pattern_collects_affected_files(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            for i in range(3):
                j_store.start_journey(prompt=f"change {i}")
                j_store.complete_journey(
                    f"j-{i + 1:03d}",
                    outcome=JourneyOutcome.FAILURE,
                    files_changed=["src/db.py", f"src/handler_{i}.py"],
                    review_findings=[
                        {"category": "testing", "severity": "warning", "message": "No tests"},
                    ],
                )

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            testing_patterns = [p for p in report.patterns_found if p.category == "testing"]
            assert len(testing_patterns) == 1
            # db.py appears in all 3 failures
            assert "src/db.py" in testing_patterns[0].affected_files


class TestPracticeGeneration:
    def test_generates_practice_from_recurring_pattern(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            # Create recurring security failures
            for i in range(3):
                j_store.start_journey(prompt=f"security change {i}")
                j_store.complete_journey(
                    f"j-{i + 1:03d}",
                    outcome=JourneyOutcome.FAILURE,
                    files_changed=["src/api.py"],
                    review_findings=[
                        {"category": "security", "severity": "blocker", "message": "Hardcoded secret"},
                    ],
                    blocker_count=1,
                )

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            assert report.practices_generated >= 1

            # Check the practice was saved
            practices = p_store.list_all()
            learned = [p for p in practices if p.source_type.value == "learned"]
            assert len(learned) >= 1
            assert "security" in learned[0].tags or learned[0].category == PracticeCategory.SECURITY

    def test_no_practice_for_single_failure(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            j_store.start_journey(prompt="one-off failure")
            j_store.complete_journey(
                "j-001",
                outcome=JourneyOutcome.FAILURE,
                review_findings=[
                    {"category": "completeness", "severity": "warning", "message": "TODO left"},
                ],
            )

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            # Single failure shouldn't generate a practice (frequency < 2)
            assert report.practices_generated == 0

    def test_no_duplicate_practices(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            for i in range(3):
                j_store.start_journey(prompt=f"fail {i}")
                j_store.complete_journey(
                    f"j-{i + 1:03d}",
                    outcome=JourneyOutcome.FAILURE,
                    review_findings=[
                        {"category": "testing", "severity": "warning", "message": "Missing tests"},
                    ],
                )

            engine = LearningEngine(j_store, p_store)

            # Run twice
            engine.analyze()
            report2 = engine.analyze()

            # Second run should not generate duplicate practices
            assert report2.practices_generated == 0


class TestConfidenceUpdate:
    def test_updates_practice_confidence(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            # Create a practice
            practice = Practice(
                id="sec-sql",
                category=PracticeCategory.SECURITY,
                title="Use parameterized queries",
                practice="Never use string formatting in SQL",
                why="Prevents SQL injection",
            )
            p_store.save(practice)

            # Create journeys that reference this practice
            j_store.start_journey(prompt="fix query 1")
            j_store.complete_journey(
                "j-001",
                outcome=JourneyOutcome.SUCCESS,
                injected_practice_ids=["sec-sql"],
            )
            j_store.start_journey(prompt="fix query 2")
            j_store.complete_journey(
                "j-002",
                outcome=JourneyOutcome.SUCCESS,
                injected_practice_ids=["sec-sql"],
            )
            j_store.start_journey(prompt="fix query 3")
            j_store.complete_journey(
                "j-003",
                outcome=JourneyOutcome.FAILURE,
                injected_practice_ids=["sec-sql"],
            )

            engine = LearningEngine(j_store, p_store)
            report = engine.analyze()

            assert report.practices_updated > 0

            # Check the practice was updated
            updated = p_store.load("sec-sql")
            assert updated.applied_count == 3
            assert updated.success_count == 2
            assert updated.failure_count == 1


class TestFailureSummary:
    def test_failure_summary(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            j_store.start_journey(prompt="bad change")
            j_store.complete_journey(
                "j-001",
                outcome=JourneyOutcome.FAILURE,
                review_findings=[
                    {"category": "security", "message": "SQL injection"},
                ],
            )

            engine = LearningEngine(j_store, p_store)
            summary = engine.get_failure_summary()

            assert "j-001" in summary
            assert "security" in summary

    def test_no_failures_summary(self):
        with TemporaryDirectory() as tmpdir:
            j_store, p_store = _setup_stores(tmpdir)

            engine = LearningEngine(j_store, p_store)
            summary = engine.get_failure_summary()

            assert "No failures" in summary


class TestLearningReport:
    def test_report_with_patterns(self):
        report = LearningReport(
            total_journeys_analyzed=20,
            total_successes=15,
            total_failures=5,
            patterns_found=[
                FailurePattern(
                    id="fp-security-3",
                    description="Security issues recurring",
                    category="security",
                    frequency=3,
                ),
            ],
            practices_generated=1,
            practices_updated=3,
        )
        formatted = format_learning_report(report)
        assert "20 journeys" in formatted
        assert "5 failures" in formatted
        assert "Patterns found" in formatted
        assert "Security issues" in formatted
        assert "New practices generated: 1" in formatted

    def test_report_no_patterns(self):
        report = LearningReport(
            total_journeys_analyzed=10,
            total_successes=10,
            total_failures=0,
        )
        formatted = format_learning_report(report)
        assert "No actionable patterns" in formatted

    def test_empty_report(self):
        report = LearningReport()
        formatted = format_learning_report(report)
        assert "[CodeCradle Learning Engine]" in formatted
