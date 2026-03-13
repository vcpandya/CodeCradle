"""Pillar 9: Confidence Scoring — Score changes to determine review depth.

Factors that reduce confidence (higher risk):
- Touches critical paths (auth, payments, data mutations)
- Large blast radius (many files changed)
- Low test coverage in affected areas
- Similar changes failed in the past
- Complex changes (new files, schema changes, API surface changes)

Factors that increase confidence (lower risk):
- Small, isolated changes
- High existing test coverage
- Documentation/config-only changes
- Previously successful similar changes
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class RiskLevel(str, Enum):
    LOW = "low"          # Score 0.7-1.0: light review
    MEDIUM = "medium"    # Score 0.4-0.7: standard review
    HIGH = "high"        # Score 0.0-0.4: deep review


# File patterns that indicate critical paths
CRITICAL_PATH_PATTERNS = [
    r"auth",
    r"login",
    r"password",
    r"session",
    r"token",
    r"payment",
    r"billing",
    r"checkout",
    r"stripe",
    r"charge",
    r"migration",
    r"schema",
    r"permission",
    r"role",
    r"secret",
    r"credential",
    r"encrypt",
    r"certificate",
]

# File patterns that are low risk
LOW_RISK_PATTERNS = [
    r"readme",
    r"changelog",
    r"\.md$",
    r"\.txt$",
    r"\.json$",
    r"\.ya?ml$",
    r"\.css$",
    r"\.scss$",
    r"test[s_]",
    r"spec[s_]",
    r"__test__",
    r"\.test\.",
    r"\.spec\.",
]

# Patterns in diffs that indicate high complexity
HIGH_COMPLEXITY_PATTERNS = [
    r"CREATE\s+TABLE",
    r"ALTER\s+TABLE",
    r"DROP\s+TABLE",
    r"class\s+\w+Migration",
    r"def\s+(delete|destroy|remove|drop)",
    r"rm\s+-rf",
    r"force.*push",
    r"\.env",
    r"SECRET",
    r"API_KEY",
]


@dataclass
class ChangeProfile:
    """Profile of changes made during a session."""

    changed_files: list[str] = field(default_factory=list)
    new_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)
    diff_content: str = ""
    lines_added: int = 0
    lines_removed: int = 0

    @property
    def total_files(self) -> int:
        return len(self.changed_files) + len(self.new_files) + len(self.deleted_files)

    @property
    def all_affected_files(self) -> list[str]:
        return self.changed_files + self.new_files + self.deleted_files


@dataclass
class ConfidenceScore:
    """Computed confidence score with breakdown."""

    score: float  # 0.0 (no confidence) to 1.0 (full confidence)
    risk_level: RiskLevel
    factors: list[str] = field(default_factory=list)
    critical_paths_touched: list[str] = field(default_factory=list)
    complexity_signals: list[str] = field(default_factory=list)

    @property
    def review_depth(self) -> str:
        if self.risk_level == RiskLevel.LOW:
            return "light"
        if self.risk_level == RiskLevel.MEDIUM:
            return "standard"
        return "deep"


def compute_confidence(profile: ChangeProfile) -> ConfidenceScore:
    """Compute a confidence score for a set of changes.

    Returns a score between 0.0 and 1.0 with breakdown of contributing factors.
    """
    score = 1.0
    factors: list[str] = []
    critical_paths: list[str] = []
    complexity_signals: list[str] = []

    # --- Factor: Number of files changed ---
    file_count = profile.total_files
    if file_count == 0:
        return ConfidenceScore(
            score=1.0,
            risk_level=RiskLevel.LOW,
            factors=["No files changed"],
        )

    if file_count > 10:
        score -= 0.2
        factors.append(f"Large change: {file_count} files affected (-0.20)")
    elif file_count > 5:
        score -= 0.1
        factors.append(f"Moderate change: {file_count} files affected (-0.10)")

    # --- Factor: Lines changed ---
    total_lines = profile.lines_added + profile.lines_removed
    if total_lines > 500:
        score -= 0.15
        factors.append(f"Large diff: {total_lines} lines changed (-0.15)")
    elif total_lines > 200:
        score -= 0.08
        factors.append(f"Moderate diff: {total_lines} lines changed (-0.08)")

    # --- Factor: Critical paths touched ---
    for file_path in profile.all_affected_files:
        file_lower = file_path.lower()
        for pattern in CRITICAL_PATH_PATTERNS:
            if re.search(pattern, file_lower):
                if file_path not in critical_paths:
                    critical_paths.append(file_path)
                    score -= 0.15
                    factors.append(f"Critical path: {file_path} (-0.15)")
                break

    # --- Factor: File deletions ---
    if profile.deleted_files:
        score -= 0.1 * len(profile.deleted_files)
        factors.append(f"Deleted {len(profile.deleted_files)} file(s) (-{0.1 * len(profile.deleted_files):.2f})")

    # --- Factor: New files (lower risk than changes, but adds scope) ---
    if len(profile.new_files) > 3:
        score -= 0.05
        factors.append(f"Many new files: {len(profile.new_files)} (-0.05)")

    # --- Factor: High complexity patterns in diff ---
    if profile.diff_content:
        for pattern in HIGH_COMPLEXITY_PATTERNS:
            matches = re.findall(pattern, profile.diff_content, re.IGNORECASE)
            if matches:
                signal = f"Complexity signal: {pattern} ({len(matches)} occurrence(s))"
                complexity_signals.append(signal)
                score -= 0.1
                factors.append(f"{signal} (-0.10)")

    # --- Factor: Low-risk files boost ---
    low_risk_count = sum(
        1 for f in profile.all_affected_files
        if any(re.search(p, f.lower()) for p in LOW_RISK_PATTERNS)
    )
    if low_risk_count == file_count and file_count > 0:
        score += 0.15
        factors.append(f"All files are low-risk (docs/config/tests) (+0.15)")

    # Clamp score
    score = max(0.0, min(1.0, score))

    # Determine risk level
    if score >= 0.7:
        risk_level = RiskLevel.LOW
    elif score >= 0.4:
        risk_level = RiskLevel.MEDIUM
    else:
        risk_level = RiskLevel.HIGH

    return ConfidenceScore(
        score=round(score, 2),
        risk_level=risk_level,
        factors=factors,
        critical_paths_touched=critical_paths,
        complexity_signals=complexity_signals,
    )


def format_confidence(cs: ConfidenceScore) -> str:
    """Format confidence score for display."""
    lines = [
        f"Confidence: {cs.score:.2f} ({cs.risk_level.value.upper()}) → {cs.review_depth} review",
    ]

    if cs.critical_paths_touched:
        lines.append(f"Critical paths: {', '.join(cs.critical_paths_touched)}")

    if cs.factors:
        lines.append("Factors:")
        for f in cs.factors:
            lines.append(f"  {f}")

    return "\n".join(lines)
