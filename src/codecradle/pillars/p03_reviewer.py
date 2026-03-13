"""Pillar 3: Reviewer — Validate changes against best practices after Claude finishes.

Runs on the Stop hook. Reviews what Claude changed and validates against:
1. Best practices from the bank (relevant to what was changed)
2. Test coverage expectations (were tests added/updated?)
3. Change completeness (partial implementations, missing error handling)
4. Code quality signals (complexity, dead patterns)

Review depth is adaptive, driven by P9 Confidence Scoring:
- HIGH confidence → light review (just critical checks)
- MEDIUM confidence → standard review (practices + tests)
- LOW confidence → deep review (full validation, blocks if issues found)
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from codecradle.bank.models import Practice, PracticeCategory, PracticeSeverity
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p09_confidence import (
    ChangeProfile,
    ConfidenceScore,
    RiskLevel,
    compute_confidence,
)


class ReviewSeverity(str, Enum):
    BLOCKER = "blocker"      # Must fix before accepting
    WARNING = "warning"      # Should fix but not blocking
    SUGGESTION = "suggestion"  # Nice to have


@dataclass
class ReviewFinding:
    """A single issue found during review."""

    severity: ReviewSeverity
    category: str
    message: str
    file_path: str = ""
    practice_id: str = ""  # Links back to the practice that triggered this


@dataclass
class ReviewResult:
    """Complete review output."""

    findings: list[ReviewFinding] = field(default_factory=list)
    confidence: ConfidenceScore | None = None
    change_profile: ChangeProfile | None = None
    review_depth: str = "standard"

    @property
    def passed(self) -> bool:
        return not self.should_block

    @property
    def blockers(self) -> list[ReviewFinding]:
        return [f for f in self.findings if f.severity == ReviewSeverity.BLOCKER]

    @property
    def warnings(self) -> list[ReviewFinding]:
        return [f for f in self.findings if f.severity == ReviewSeverity.WARNING]

    @property
    def suggestions(self) -> list[ReviewFinding]:
        return [f for f in self.findings if f.severity == ReviewSeverity.SUGGESTION]

    @property
    def should_block(self) -> bool:
        return len(self.blockers) > 0


class Reviewer:
    """Reviews changes made by Claude Code against best practices."""

    def __init__(self, store: PracticeStore, project_root: Path | None = None):
        self.store = store
        self.project_root = project_root or Path.cwd()

    def review(self) -> ReviewResult:
        """Run a full review of current uncommitted changes."""
        # 1. Build change profile from git
        profile = self._build_change_profile()
        if profile.total_files == 0:
            return ReviewResult(
                change_profile=profile,
                confidence=compute_confidence(profile),
                passed=True,
            )

        # 2. Compute confidence score (P9)
        confidence = compute_confidence(profile)

        # 3. Determine review depth
        review_depth = confidence.review_depth

        # 4. Run review checks based on depth
        findings: list[ReviewFinding] = []

        # Always run: critical practice checks
        findings.extend(self._check_critical_practices(profile))

        # Standard+: check for test coverage
        if review_depth in ("standard", "deep"):
            findings.extend(self._check_test_coverage(profile))
            findings.extend(self._check_relevant_practices(profile))

        # Deep: full validation
        if review_depth == "deep":
            findings.extend(self._check_completeness(profile))
            findings.extend(self._check_security_patterns(profile))

        passed = not any(f.severity == ReviewSeverity.BLOCKER for f in findings)

        return ReviewResult(
            findings=findings,
            confidence=confidence,
            change_profile=profile,
            review_depth=review_depth,
            passed=passed,
        )

    def _build_change_profile(self) -> ChangeProfile:
        """Build a change profile from git diff of uncommitted changes."""
        try:
            # Get list of changed files
            diff_stat = subprocess.run(
                ["git", "diff", "--name-status", "HEAD"],
                capture_output=True,
                text=True,
                cwd=str(self.project_root),
                timeout=10,
            )

            # Also include staged changes
            diff_stat_staged = subprocess.run(
                ["git", "diff", "--name-status", "--cached"],
                capture_output=True,
                text=True,
                cwd=str(self.project_root),
                timeout=10,
            )

            # Also include untracked files
            untracked = subprocess.run(
                ["git", "ls-files", "--others", "--exclude-standard"],
                capture_output=True,
                text=True,
                cwd=str(self.project_root),
                timeout=10,
            )

            changed: list[str] = []
            new: list[str] = []
            deleted: list[str] = []

            for output in [diff_stat.stdout, diff_stat_staged.stdout]:
                for line in output.strip().split("\n"):
                    if not line.strip():
                        continue
                    parts = line.split("\t", 1)
                    if len(parts) < 2:
                        continue
                    status, file_path = parts[0].strip(), parts[1].strip()
                    if status.startswith("A"):
                        new.append(file_path)
                    elif status.startswith("D"):
                        deleted.append(file_path)
                    elif status.startswith("M") or status.startswith("R"):
                        changed.append(file_path)

            for line in untracked.stdout.strip().split("\n"):
                if line.strip() and line.strip() not in new:
                    new.append(line.strip())

            # Get full diff content
            diff_content_result = subprocess.run(
                ["git", "diff", "HEAD"],
                capture_output=True,
                text=True,
                cwd=str(self.project_root),
                timeout=10,
            )

            diff_content = diff_content_result.stdout

            # Count lines
            lines_added = len(re.findall(r"^\+[^+]", diff_content, re.MULTILINE))
            lines_removed = len(re.findall(r"^-[^-]", diff_content, re.MULTILINE))

            # Deduplicate
            changed = list(set(changed))
            new = list(set(new))
            deleted = list(set(deleted))

            return ChangeProfile(
                changed_files=changed,
                new_files=new,
                deleted_files=deleted,
                diff_content=diff_content,
                lines_added=lines_added,
                lines_removed=lines_removed,
            )

        except (subprocess.SubprocessError, FileNotFoundError):
            # Not a git repo or git not available
            return ChangeProfile()

    def _check_critical_practices(self, profile: ChangeProfile) -> list[ReviewFinding]:
        """Check critical practices against changed files."""
        findings = []
        critical_practices = [
            p for p in self.store.list_all()
            if p.severity == PracticeSeverity.CRITICAL
        ]

        for practice in critical_practices:
            violations = self._check_practice_violation(practice, profile)
            findings.extend(violations)

        return findings

    def _check_relevant_practices(self, profile: ChangeProfile) -> list[ReviewFinding]:
        """Check non-critical practices relevant to the changed files."""
        findings = []
        all_files_str = " ".join(profile.all_affected_files).lower()

        for practice in self.store.list_all():
            if practice.severity == PracticeSeverity.CRITICAL:
                continue  # Already checked above

            # Check if practice triggers match any changed file
            is_relevant = False
            for trigger in practice.context_triggers:
                if trigger.lower() in all_files_str or trigger.lower() in profile.diff_content.lower():
                    is_relevant = True
                    break

            if is_relevant:
                violations = self._check_practice_violation(practice, profile)
                findings.extend(violations)

        return findings

    def _check_practice_violation(
        self, practice: Practice, profile: ChangeProfile
    ) -> list[ReviewFinding]:
        """Check if a specific practice is violated in the changes."""
        findings = []
        diff_lower = profile.diff_content.lower()

        # Check anti-patterns in the diff
        if practice.anti_pattern:
            anti_patterns = [
                p.strip().lower()
                for p in practice.anti_pattern.split(",")
                if p.strip()
            ]
            for pattern in anti_patterns:
                if pattern in diff_lower:
                    severity = (
                        ReviewSeverity.BLOCKER
                        if practice.severity == PracticeSeverity.CRITICAL
                        else ReviewSeverity.WARNING
                    )
                    findings.append(ReviewFinding(
                        severity=severity,
                        category=practice.category.value,
                        message=f"Anti-pattern detected: {practice.anti_pattern}\n"
                                f"Practice: {practice.title} — {practice.practice}",
                        practice_id=practice.id,
                    ))

        return findings

    def _check_test_coverage(self, profile: ChangeProfile) -> list[ReviewFinding]:
        """Check if tests were added/updated for changed source files."""
        findings = []
        source_files = [
            f for f in profile.changed_files + profile.new_files
            if self._is_source_file(f) and not self._is_test_file(f)
        ]

        if not source_files:
            return findings

        test_files = [
            f for f in profile.changed_files + profile.new_files
            if self._is_test_file(f)
        ]

        # Check if any source files were changed without corresponding test updates
        untested_files = []
        for src in source_files:
            has_test = False
            src_stem = Path(src).stem.replace(".", "_")
            for test in test_files:
                test_name = Path(test).stem.lower()
                if src_stem.lower() in test_name or test_name.replace("test_", "") == src_stem.lower():
                    has_test = True
                    break
            if not has_test:
                untested_files.append(src)

        if untested_files and not test_files:
            # No test files at all were modified — this is a warning
            findings.append(ReviewFinding(
                severity=ReviewSeverity.WARNING,
                category="testing",
                message=(
                    f"Source files changed without corresponding test updates:\n"
                    + "\n".join(f"  - {f}" for f in untested_files[:5])
                    + ("\n  ..." if len(untested_files) > 5 else "")
                    + "\nConsider adding or updating tests for these changes."
                ),
            ))

        return findings

    def _check_completeness(self, profile: ChangeProfile) -> list[ReviewFinding]:
        """Deep check: look for signs of incomplete implementation."""
        findings = []
        diff = profile.diff_content

        # Check for TODO/FIXME/HACK in new code
        todo_matches = re.findall(
            r"^\+.*(?:TODO|FIXME|HACK|XXX|TEMP).*$",
            diff,
            re.MULTILINE | re.IGNORECASE,
        )
        if todo_matches:
            findings.append(ReviewFinding(
                severity=ReviewSeverity.WARNING,
                category="completeness",
                message=(
                    f"Found {len(todo_matches)} TODO/FIXME/HACK comment(s) in new code:\n"
                    + "\n".join(f"  {m.strip()[:100]}" for m in todo_matches[:5])
                ),
            ))

        # Check for empty except/catch blocks
        empty_except = re.findall(
            r"^\+\s*except.*:\s*$\n^\+\s*pass\s*$",
            diff,
            re.MULTILINE,
        )
        if empty_except:
            findings.append(ReviewFinding(
                severity=ReviewSeverity.WARNING,
                category="code_quality",
                message=f"Found {len(empty_except)} empty except/catch block(s) — errors may be silently swallowed.",
            ))

        # Check for hardcoded credentials/secrets patterns
        secret_patterns = [
            r'^\+.*(?:password|secret|api_key|apikey)\s*=\s*["\'][^"\']+["\']',
            r"^\+.*(?:password|secret|api_key|apikey)\s*=\s*['\"][^'\"]+['\"]",
        ]
        for pattern in secret_patterns:
            matches = re.findall(pattern, diff, re.MULTILINE | re.IGNORECASE)
            if matches:
                findings.append(ReviewFinding(
                    severity=ReviewSeverity.BLOCKER,
                    category="security",
                    message=(
                        "Possible hardcoded secret detected in new code:\n"
                        + "\n".join(f"  {m.strip()[:100]}" for m in matches[:3])
                        + "\nSecrets should be loaded from environment variables."
                    ),
                ))
                break  # One finding is enough

        return findings

    def _check_security_patterns(self, profile: ChangeProfile) -> list[ReviewFinding]:
        """Deep check: look for common security anti-patterns."""
        findings = []
        diff = profile.diff_content

        # SQL injection risk: string formatting in queries
        sql_injection_patterns = [
            r'^\+.*(?:execute|query)\s*\(\s*f["\']',
            r'^\+.*(?:execute|query)\s*\(\s*["\'].*%s',
            r"^\+.*(?:execute|query)\s*\(\s*.*\+\s*",
        ]
        for pattern in sql_injection_patterns:
            matches = re.findall(pattern, diff, re.MULTILINE)
            if matches:
                findings.append(ReviewFinding(
                    severity=ReviewSeverity.BLOCKER,
                    category="security",
                    message=(
                        "Potential SQL injection risk — string formatting in query:\n"
                        + "\n".join(f"  {m.strip()[:100]}" for m in matches[:3])
                        + "\nUse parameterized queries instead."
                    ),
                ))
                break

        # eval/exec usage
        eval_matches = re.findall(
            r"^\+.*\b(?:eval|exec)\s*\(",
            diff,
            re.MULTILINE,
        )
        if eval_matches:
            findings.append(ReviewFinding(
                severity=ReviewSeverity.BLOCKER,
                category="security",
                message=(
                    f"Found {len(eval_matches)} use(s) of eval/exec — high risk of code injection:\n"
                    + "\n".join(f"  {m.strip()[:100]}" for m in eval_matches[:3])
                ),
            ))

        # innerHTML / dangerouslySetInnerHTML
        inner_html = re.findall(
            r"^\+.*(?:innerHTML|dangerouslySetInnerHTML)",
            diff,
            re.MULTILINE,
        )
        if inner_html:
            findings.append(ReviewFinding(
                severity=ReviewSeverity.WARNING,
                category="security",
                message=(
                    f"Found {len(inner_html)} use(s) of innerHTML/dangerouslySetInnerHTML — XSS risk.\n"
                    "Ensure content is properly sanitized before rendering."
                ),
            ))

        return findings

    def _is_source_file(self, path: str) -> bool:
        """Check if a file is a source code file."""
        extensions = {
            ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go",
            ".rs", ".rb", ".cpp", ".c", ".cs",
        }
        return Path(path).suffix in extensions

    def _is_test_file(self, path: str) -> bool:
        """Check if a file is a test file."""
        lower = path.lower()
        return any(p in lower for p in [
            "test_", "_test.", ".test.", ".spec.", "tests/", "test/",
            "__tests__/", "specs/",
        ])


def format_review(result: ReviewResult) -> str:
    """Format review result for display in the Stop hook."""
    lines: list[str] = []

    # Header with confidence
    if result.confidence:
        lines.append(
            f"[CodeCradle Review] "
            f"Confidence: {result.confidence.score:.2f} ({result.confidence.risk_level.value}) | "
            f"Review depth: {result.review_depth} | "
            f"Files: {result.change_profile.total_files if result.change_profile else 0}"
        )
    else:
        lines.append("[CodeCradle Review]")

    if not result.findings:
        lines.append("\nAll checks passed. No issues found.")
        return "\n".join(lines)

    # Blockers (must fix)
    if result.blockers:
        lines.append(f"\nBLOCKERS ({len(result.blockers)}) — must fix:")
        for f in result.blockers:
            lines.append(f"  [{f.category}] {f.message}")

    # Warnings
    if result.warnings:
        lines.append(f"\nWARNINGS ({len(result.warnings)}):")
        for f in result.warnings:
            lines.append(f"  [{f.category}] {f.message}")

    # Suggestions
    if result.suggestions:
        lines.append(f"\nSUGGESTIONS ({len(result.suggestions)}):")
        for f in result.suggestions:
            lines.append(f"  [{f.category}] {f.message}")

    if result.should_block:
        lines.append(
            "\nPlease address the BLOCKER issues above before finalizing."
        )

    return "\n".join(lines)
