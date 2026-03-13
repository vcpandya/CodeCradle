"""Pillar 5: Learning Engine — Extract patterns from journeys, build failure→prevention loop.

Analyzes journey history to:
1. Identify recurring failure patterns (same files, same categories)
2. Generate preventive practices from failures
3. Update practice confidence scores based on outcomes
4. Link practices to the failures they prevent

The feedback loop:
  Failure journey → extract pattern → generate practice → inject on similar prompts → prevent failure
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from codecradle.bank.models import (
    Practice,
    PracticeCategory,
    PracticeSeverity,
    PracticeSourceType,
)
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p04_journey_tracker import (
    JourneyEntry,
    JourneyOutcome,
    JourneyStore,
)


@dataclass
class FailurePattern:
    """A recurring failure pattern extracted from journey history."""

    id: str
    description: str
    category: str  # "security", "testing", "api", etc.
    frequency: int = 0
    affected_files: list[str] = field(default_factory=list)
    common_findings: list[str] = field(default_factory=list)
    journey_ids: list[str] = field(default_factory=list)
    suggested_practice: str = ""


@dataclass
class LearningReport:
    """Report from a learning analysis run."""

    patterns_found: list[FailurePattern] = field(default_factory=list)
    practices_generated: int = 0
    practices_updated: int = 0
    total_journeys_analyzed: int = 0
    total_failures: int = 0
    total_successes: int = 0


class LearningEngine:
    """Analyzes journey history to extract patterns and improve practices."""

    # Map review finding categories to practice categories
    CATEGORY_MAP = {
        "security": PracticeCategory.SECURITY,
        "testing": PracticeCategory.TESTING,
        "completeness": PracticeCategory.CODE_STRUCTURE,
        "critical_practice": PracticeCategory.SECURITY,
        "unused_import": PracticeCategory.CODE_STRUCTURE,
        "dead_function": PracticeCategory.CODE_STRUCTURE,
        "empty_stub": PracticeCategory.CODE_STRUCTURE,
        "frontend_backend_disconnect": PracticeCategory.API_DESIGN,
        "orphan_endpoint": PracticeCategory.API_DESIGN,
    }

    def __init__(self, journey_store: JourneyStore, practice_store: PracticeStore):
        self.journey_store = journey_store
        self.practice_store = practice_store

    def analyze(self, lookback: int = 50) -> LearningReport:
        """Run a full learning analysis on recent journeys.

        Args:
            lookback: Number of recent journeys to analyze.

        Returns:
            LearningReport with patterns found and actions taken.
        """
        report = LearningReport()

        journeys = self.journey_store.list_journeys(limit=lookback)
        report.total_journeys_analyzed = len(journeys)

        failures = [j for j in journeys if j.outcome == JourneyOutcome.FAILURE]
        successes = [j for j in journeys if j.outcome == JourneyOutcome.SUCCESS]
        report.total_failures = len(failures)
        report.total_successes = len(successes)

        if not failures:
            # No failures to learn from — just update confidence scores
            report.practices_updated = self._update_confidence_from_outcomes(journeys)
            return report

        # Step 1: Extract failure patterns
        patterns = self._extract_patterns(failures)
        report.patterns_found = patterns

        # Step 2: Generate preventive practices from patterns
        for pattern in patterns:
            if pattern.frequency >= 2:  # Only act on recurring patterns
                created = self._generate_practice(pattern, failures)
                if created:
                    report.practices_generated += 1

        # Step 3: Update confidence scores from outcomes
        report.practices_updated = self._update_confidence_from_outcomes(journeys)

        return report

    def _extract_patterns(self, failures: list[JourneyEntry]) -> list[FailurePattern]:
        """Extract recurring patterns from failed journeys."""
        patterns: list[FailurePattern] = []

        # Group by finding category
        category_failures: dict[str, list[JourneyEntry]] = {}
        for journey in failures:
            for finding in journey.review_findings:
                cat = finding.get("category", "unknown")
                category_failures.setdefault(cat, []).append(journey)

        for category, journeys in category_failures.items():
            if len(journeys) < 1:
                continue

            # Collect affected files and common findings
            all_files: list[str] = []
            all_findings: list[str] = []
            journey_ids: list[str] = []

            for j in journeys:
                all_files.extend(j.files_changed)
                journey_ids.append(j.id)
                for f in j.review_findings:
                    if f.get("category") == category:
                        all_findings.append(f.get("message", ""))

            # Find common file patterns
            file_counter = Counter(all_files)
            common_files = [f for f, c in file_counter.most_common(5)]

            pattern = FailurePattern(
                id=f"fp-{category}-{len(journeys)}",
                description=self._describe_pattern(category, all_findings),
                category=category,
                frequency=len(set(journey_ids)),
                affected_files=common_files,
                common_findings=list(set(all_findings))[:5],
                journey_ids=list(set(journey_ids)),
            )
            patterns.append(pattern)

        return patterns

    def _describe_pattern(self, category: str, findings: list[str]) -> str:
        """Generate a human-readable description of a failure pattern."""
        descriptions = {
            "security": "Security issues recurring in code changes",
            "testing": "Missing or inadequate test coverage",
            "completeness": "Incomplete implementations (TODOs, empty handlers)",
            "critical_practice": "Critical best practice violations",
            "unused_import": "Dead imports left in code",
            "dead_function": "Unreferenced functions accumulating",
            "empty_stub": "Empty function stubs left unimplemented",
            "frontend_backend_disconnect": "Frontend calling missing backend endpoints",
            "orphan_endpoint": "Backend endpoints with no frontend consumer",
        }
        base = descriptions.get(category, f"Recurring issues in category: {category}")

        if findings:
            # Add the most common specific finding
            finding_counter = Counter(findings)
            top_finding = finding_counter.most_common(1)[0][0]
            if top_finding and len(top_finding) > 10:
                base += f". Common: {top_finding[:100]}"

        return base

    def _generate_practice(
        self, pattern: FailurePattern, failures: list[JourneyEntry]
    ) -> Practice | None:
        """Generate a preventive practice from a failure pattern."""
        # Check if we already have a learned practice for this pattern
        existing = self.practice_store.list_all()
        for p in existing:
            if p.source_type == PracticeSourceType.LEARNED and pattern.id in p.prevents:
                return None  # Already learned

        practice_category = self.CATEGORY_MAP.get(
            pattern.category, PracticeCategory.CODE_STRUCTURE
        )

        # Build context triggers from affected files
        triggers = self._extract_triggers(pattern)

        # Build the practice
        practice = Practice(
            category=practice_category,
            title=f"Prevent: {pattern.description[:60]}",
            practice=self._build_recommendation(pattern),
            why=f"This pattern caused {pattern.frequency} failure(s) in recent interactions.",
            anti_pattern=", ".join(pattern.common_findings[:3]) if pattern.common_findings else "",
            context_triggers=triggers,
            source_type=PracticeSourceType.LEARNED,
            source_description=f"Auto-learned from {pattern.frequency} failures",
            severity=PracticeSeverity.RECOMMENDED,
            tags=["learned", "preventive", pattern.category],
            related_failure_ids=pattern.journey_ids,
            prevents=[pattern.id],
        )

        self.practice_store.save(practice)
        return practice

    def _build_recommendation(self, pattern: FailurePattern) -> str:
        """Build a practice recommendation from a failure pattern."""
        recommendations = {
            "security": "Review security implications before committing. Check for hardcoded secrets, SQL injection, and eval usage.",
            "testing": "Add or update tests alongside code changes. Ensure regression tests exist for bug fixes.",
            "completeness": "Complete all implementations before finishing. Remove TODOs and fill in empty handlers.",
            "critical_practice": "Follow critical best practices. Review the practices bank for applicable guidelines.",
            "unused_import": "Clean up unused imports when modifying files. Run import analysis before committing.",
            "dead_function": "Remove dead code when refactoring. Check for unreferenced functions.",
            "empty_stub": "Implement function stubs before marking work complete.",
            "frontend_backend_disconnect": "Verify frontend API calls match backend endpoints. Test end-to-end connectivity.",
            "orphan_endpoint": "Review orphan endpoints — either connect to frontend or remove.",
        }
        return recommendations.get(
            pattern.category,
            f"Address recurring {pattern.category} issues before completing changes.",
        )

    def _extract_triggers(self, pattern: FailurePattern) -> list[str]:
        """Extract context triggers from a failure pattern's affected files."""
        triggers = set()

        for file_path in pattern.affected_files:
            # Extract meaningful path segments
            parts = Path(file_path).parts
            for part in parts:
                name = part.lower().replace("_", " ").replace("-", " ")
                if len(name) > 2 and name not in ("src", "lib", "app", "test", "tests"):
                    triggers.add(name.split(".")[0])

        # Add category as trigger
        triggers.add(pattern.category)

        return sorted(triggers)[:10]

    def _update_confidence_from_outcomes(self, journeys: list[JourneyEntry]) -> int:
        """Update practice confidence based on journey outcomes."""
        updated = 0
        practices = self.practice_store.list_all()

        for journey in journeys:
            if journey.outcome not in (JourneyOutcome.SUCCESS, JourneyOutcome.FAILURE):
                continue

            for p_id in journey.injected_practice_ids:
                for practice in practices:
                    if practice.id == p_id:
                        practice.applied_count += 1
                        if journey.outcome == JourneyOutcome.SUCCESS:
                            practice.success_count += 1
                        else:
                            practice.failure_count += 1
                        practice.update_confidence()
                        self.practice_store.save(practice)
                        updated += 1

        return updated

    def get_failure_summary(self, limit: int = 10) -> str:
        """Get a formatted summary of recent failures for analysis."""
        failures = self.journey_store.get_failures(limit=limit)
        if not failures:
            return "No failures recorded."

        lines = [f"Recent failures ({len(failures)}):"]
        for f in failures:
            ts = f.timestamp[:19].replace("T", " ")
            findings = ", ".join(
                d.get("category", "?") for d in f.review_findings[:3]
            )
            lines.append(
                f"  {f.id} [{ts}] {f.prompt_summary[:60]} "
                f"— findings: {findings or 'none'}"
            )
        return "\n".join(lines)


def format_learning_report(report: LearningReport) -> str:
    """Format a learning report for display."""
    lines = [
        f"[CodeCradle Learning Engine] Analyzed {report.total_journeys_analyzed} journeys "
        f"({report.total_successes} success, {report.total_failures} failures)",
    ]

    if report.patterns_found:
        lines.append(f"  Patterns found: {len(report.patterns_found)}")
        for pattern in report.patterns_found:
            lines.append(
                f"    - {pattern.description[:80]} "
                f"(frequency: {pattern.frequency})"
            )

    if report.practices_generated:
        lines.append(f"  New practices generated: {report.practices_generated}")

    if report.practices_updated:
        lines.append(f"  Practice confidence scores updated: {report.practices_updated}")

    if not report.patterns_found and not report.practices_updated:
        lines.append("  No actionable patterns found.")

    return "\n".join(lines)
