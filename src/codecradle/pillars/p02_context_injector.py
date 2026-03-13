"""Pillar 2: Context Injector — Inject relevant best practices and preventive warnings.

Retrieves context from multiple sources and assembles it into a focused injection:
1. Semantic search on the Best Practices Bank (via LEANN)
2. Keyword trigger matching (direct match on practice context_triggers)
3. Category-based retrieval (aligned to P1's change type classification)
4. Preventive warnings from past failure patterns (P5 feedback loop)
5. Testing guidance tailored to the type of change

The injection is proportional — simple changes get minimal context,
complex changes get comprehensive guidance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from codecradle.bank.models import Practice, PracticeCategory, PracticeSeverity, PreventiveWarning
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p01_input_enhancer import PromptAnalysis, PromptType


# Maps P1 prompt types to relevant practice categories
PROMPT_TYPE_TO_CATEGORIES: dict[PromptType, list[PracticeCategory]] = {
    PromptType.FEATURE: [
        PracticeCategory.CODE_STRUCTURE,
        PracticeCategory.SECURITY,
        PracticeCategory.UI_UX,
        PracticeCategory.TESTING,
        PracticeCategory.PERFORMANCE,
        PracticeCategory.SCALABILITY,
        PracticeCategory.REUSABILITY,
    ],
    PromptType.BUGFIX: [
        PracticeCategory.TESTING,
        PracticeCategory.OPERATIONAL,
        PracticeCategory.CODE_STRUCTURE,
    ],
    PromptType.REFACTOR: [
        PracticeCategory.CODE_STRUCTURE,
        PracticeCategory.REUSABILITY,
        PracticeCategory.TESTING,
        PracticeCategory.PERFORMANCE,
    ],
    PromptType.TESTING: [
        PracticeCategory.TESTING,
        PracticeCategory.CODE_STRUCTURE,
    ],
    PromptType.CONFIGURATION: [
        PracticeCategory.SECURITY,
        PracticeCategory.OPERATIONAL,
    ],
    PromptType.DOCUMENTATION: [],
    PromptType.QUESTION: [],
    PromptType.UNKNOWN: [
        PracticeCategory.CODE_STRUCTURE,
        PracticeCategory.TESTING,
        PracticeCategory.SECURITY,
    ],
}

# Testing guidance templates keyed by prompt type
TESTING_GUIDANCE: dict[PromptType, str] = {
    PromptType.FEATURE: (
        "Testing guidance for new feature:\n"
        "  - Write unit tests for all new functions/methods\n"
        "  - Add integration test covering the happy path end-to-end\n"
        "  - Test error/edge cases: empty input, boundary values, unauthorized access\n"
        "  - If UI changes: verify rendering, interaction states, accessibility\n"
        "  - If API changes: test request validation, response format, error codes"
    ),
    PromptType.BUGFIX: (
        "Testing guidance for bug fix:\n"
        "  - Write a regression test that reproduces the bug FIRST\n"
        "  - Verify the fix doesn't break adjacent functionality\n"
        "  - Check for similar patterns elsewhere that might have the same bug\n"
        "  - Test the exact scenario from the bug report"
    ),
    PromptType.REFACTOR: (
        "Testing guidance for refactor:\n"
        "  - Ensure all existing tests still pass (no behavior change)\n"
        "  - If coverage was low, add tests before refactoring\n"
        "  - Run the full test suite, not just affected modules"
    ),
}


class InjectionDepth(str, Enum):
    """How much context to inject, based on change complexity."""
    MINIMAL = "minimal"    # 0-2 practices (simple changes)
    MODERATE = "moderate"  # 3-5 practices (standard changes)
    DEEP = "deep"          # 6-10 practices (complex/risky changes)


@dataclass
class InjectionResult:
    """The assembled context injection."""

    practices: list[Practice] = field(default_factory=list)
    preventive_warnings: list[PreventiveWarning] = field(default_factory=list)
    testing_guidance: str = ""
    depth: InjectionDepth = InjectionDepth.MODERATE
    prompt_type: PromptType = PromptType.UNKNOWN

    @property
    def has_content(self) -> bool:
        return bool(self.practices or self.preventive_warnings or self.testing_guidance)


class ContextInjector:
    """Retrieves and assembles contextual best practices for injection."""

    def __init__(
        self,
        store: PracticeStore,
        vector_store=None,
        graph_store=None,
    ):
        self.store = store
        self.vector_store = vector_store
        self.graph_store = graph_store

    def inject(
        self,
        prompt: str,
        analysis: PromptAnalysis | None = None,
    ) -> InjectionResult:
        """Build the full context injection for a user prompt.

        Args:
            prompt: The raw user prompt.
            analysis: P1's analysis result (if available).

        Returns:
            InjectionResult with all assembled context.
        """
        prompt_type = analysis.prompt_type if analysis else PromptType.UNKNOWN
        depth = self._determine_depth(prompt, analysis)

        max_practices = {
            InjectionDepth.MINIMAL: 2,
            InjectionDepth.MODERATE: 5,
            InjectionDepth.DEEP: 10,
        }[depth]

        # Collect practices from multiple retrieval strategies
        candidates: list[tuple[Practice, float]] = []

        # Strategy 1: Keyword trigger matching (fast, precise)
        trigger_matches = self._match_by_triggers(prompt)
        for practice in trigger_matches:
            candidates.append((practice, 0.9))

        # Strategy 2: Category-based retrieval (aligned to change type)
        category_matches = self._match_by_category(prompt_type)
        for practice in category_matches:
            if not any(c[0].id == practice.id for c in candidates):
                candidates.append((practice, 0.6))

        # Strategy 3: Semantic search via LEANN (if available)
        if self.vector_store and self.vector_store.is_ready:
            semantic_matches = self._semantic_search(prompt, max_practices)
            for practice_id, score in semantic_matches:
                practice = self.store.load(practice_id)
                if practice and not any(c[0].id == practice.id for c in candidates):
                    candidates.append((practice, score))

        # Strategy 4: Preventive warnings from past failures
        preventive_warnings = self._find_preventive_warnings(prompt, candidates)

        # Rank: severity (critical first), then score, then confidence
        candidates.sort(key=lambda c: (
            0 if c[0].severity == PracticeSeverity.CRITICAL else
            1 if c[0].severity == PracticeSeverity.RECOMMENDED else 2,
            -c[1],
            -c[0].confidence,
        ))

        # Deduplicate and limit
        seen_ids: set[str] = set()
        selected: list[Practice] = []
        for practice, _ in candidates:
            if practice.id not in seen_ids:
                seen_ids.add(practice.id)
                selected.append(practice)
            if len(selected) >= max_practices:
                break

        # Testing guidance
        testing = TESTING_GUIDANCE.get(prompt_type, "")

        return InjectionResult(
            practices=selected,
            preventive_warnings=preventive_warnings,
            testing_guidance=testing,
            depth=depth,
            prompt_type=prompt_type,
        )

    def _determine_depth(
        self,
        prompt: str,
        analysis: PromptAnalysis | None,
    ) -> InjectionDepth:
        """Determine injection depth based on prompt complexity."""
        if analysis is None:
            word_count = len(prompt.split())
            if word_count <= 10:
                return InjectionDepth.MINIMAL
            if word_count <= 30:
                return InjectionDepth.MODERATE
            return InjectionDepth.DEEP

        # Questions and docs need minimal injection
        if analysis.prompt_type in (PromptType.QUESTION, PromptType.DOCUMENTATION):
            return InjectionDepth.MINIMAL

        # Complex features with many scope items or constraints → deep
        scope_count = len(analysis.identified_scope)
        constraint_count = len(analysis.suggested_constraints)

        if scope_count >= 3 or constraint_count >= 3:
            return InjectionDepth.DEEP

        if analysis.prompt_type == PromptType.BUGFIX:
            return InjectionDepth.MODERATE

        if analysis.prompt_type in (PromptType.FEATURE, PromptType.REFACTOR):
            if scope_count >= 2 or len(prompt.split()) > 20:
                return InjectionDepth.DEEP
            return InjectionDepth.MODERATE

        return InjectionDepth.MODERATE

    def _match_by_triggers(self, prompt: str) -> list[Practice]:
        """Find practices whose context_triggers match words in the prompt."""
        prompt_words = set(prompt.lower().split())
        # Also check multi-word triggers against the full prompt
        prompt_lower = prompt.lower()

        all_practices = self.store.list_all()
        matches = []

        for practice in all_practices:
            for trigger in practice.context_triggers:
                trigger_lower = trigger.lower()
                # Match single-word triggers against prompt words
                if " " not in trigger_lower and trigger_lower in prompt_words:
                    matches.append(practice)
                    break
                # Match multi-word triggers against full prompt
                elif " " in trigger_lower and trigger_lower in prompt_lower:
                    matches.append(practice)
                    break

        return matches

    def _match_by_category(self, prompt_type: PromptType) -> list[Practice]:
        """Get top practices from categories relevant to the change type."""
        categories = PROMPT_TYPE_TO_CATEGORIES.get(prompt_type, [])
        matches = []

        for category in categories:
            category_practices = self.store.list_all(category=category)
            # Take top 2 by confidence per category
            for practice in category_practices[:2]:
                matches.append(practice)

        return matches

    def _semantic_search(self, prompt: str, top_k: int) -> list[tuple[str, float]]:
        """Search for semantically similar practices via LEANN."""
        results = self.vector_store.search(
            query=prompt,
            top_k=top_k,
            collection="practices",
        )

        return [
            (r.get("metadata", {}).get("practice_id", ""), r.get("score", 0.0))
            for r in results
            if r.get("metadata", {}).get("practice_id")
        ]

    def _find_preventive_warnings(
        self,
        prompt: str,
        candidates: list[tuple[Practice, float]],
    ) -> list[PreventiveWarning]:
        """Identify practices that prevent known failure patterns."""
        warnings = []

        for practice, score in candidates:
            if practice.prevents and practice.related_failure_ids:
                # This practice exists because of past failures
                matched_triggers = [
                    t for t in practice.context_triggers
                    if t.lower() in prompt.lower()
                ]

                warnings.append(PreventiveWarning(
                    practice=practice,
                    matched_triggers=matched_triggers or [practice.title],
                    relevance_score=score,
                    related_failure_summary=(
                        f"This practice was learned from {len(practice.related_failure_ids)} "
                        f"past failure(s). Ignoring it previously led to issues."
                    ),
                ))

        return warnings


def format_injection(result: InjectionResult) -> str:
    """Format the injection result as context text for Claude Code.

    Output is structured but concise — Claude should be able to scan it quickly.
    """
    if not result.has_content:
        return ""

    sections: list[str] = []

    # Header
    sections.append(
        f"[CodeCradle Context Injection] "
        f"Depth: {result.depth.value} | "
        f"Change type: {result.prompt_type.value}"
    )

    # Preventive warnings FIRST (most important)
    if result.preventive_warnings:
        warning_lines = ["⚠ PREVENTIVE WARNINGS (from past failures):"]
        for w in result.preventive_warnings:
            warning_lines.append(
                f"  [{w.practice.severity.value.upper()}] {w.practice.title}"
            )
            warning_lines.append(f"    → {w.practice.practice}")
            if w.related_failure_summary:
                warning_lines.append(f"    Why: {w.related_failure_summary}")
        sections.append("\n".join(warning_lines))

    # Best practices
    if result.practices:
        practice_lines = [f"Best practices to apply ({len(result.practices)}):"]
        for p in result.practices:
            severity_marker = "!" if p.severity == PracticeSeverity.CRITICAL else "-"
            practice_lines.append(f"  {severity_marker} [{p.category.value}] {p.title}")
            practice_lines.append(f"    {p.practice}")
            if p.why and p.severity == PracticeSeverity.CRITICAL:
                practice_lines.append(f"    Why: {p.why}")
            if p.anti_pattern:
                practice_lines.append(f"    Avoid: {p.anti_pattern}")
        sections.append("\n".join(practice_lines))

    # Testing guidance
    if result.testing_guidance:
        sections.append(result.testing_guidance)

    return "\n\n".join(sections)
