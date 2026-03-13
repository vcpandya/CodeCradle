"""Tests for Pillar 2: Context Injector."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.bank.models import (
    Practice,
    PracticeCategory,
    PracticeSeverity,
    PracticeSourceType,
)
from codecradle.bank.store import PracticeStore
from codecradle.pillars.p01_input_enhancer import ClarityLevel, PromptAnalysis, PromptType
from codecradle.pillars.p02_context_injector import (
    ContextInjector,
    InjectionDepth,
    format_injection,
)


def _make_store(tmpdir: str) -> PracticeStore:
    """Create a PracticeStore in a temp directory with sample practices."""
    store = PracticeStore(Path(tmpdir))

    # Performance practices
    store.save(Practice(
        id="perf-001",
        category=PracticeCategory.PERFORMANCE,
        title="Debounce search API calls",
        practice="Add 300-500ms debounce delay before sending search requests",
        why="Prevents server overload from incomplete query keypresses",
        context_triggers=["search", "typeahead", "autocomplete", "search api"],
        tags=["frontend", "api", "performance"],
        severity=PracticeSeverity.RECOMMENDED,
        confidence=0.9,
    ))

    store.save(Practice(
        id="perf-002",
        category=PracticeCategory.PERFORMANCE,
        title="Client-side caching for repeated queries",
        practice="Cache search results for prefix queries in browser memory",
        why="Avoids redundant API calls for previously-seen queries",
        context_triggers=["search", "caching", "cache"],
        tags=["frontend", "performance"],
        confidence=0.85,
    ))

    # Security practices
    store.save(Practice(
        id="sec-001",
        category=PracticeCategory.SECURITY,
        title="Sanitize all user input",
        practice="Validate and sanitize all user input at system boundaries",
        why="Prevents injection attacks (SQL, XSS, command injection)",
        context_triggers=["form", "user input", "input field"],
        tags=["security", "input"],
        severity=PracticeSeverity.CRITICAL,
        confidence=0.95,
    ))

    store.save(Practice(
        id="sec-002",
        category=PracticeCategory.SECURITY,
        title="JWT refresh token rotation",
        practice="Use short-lived access tokens with rotating refresh tokens",
        why="Limits damage window if token is compromised",
        context_triggers=["auth", "jwt", "token", "login", "authentication"],
        tags=["security", "auth"],
        severity=PracticeSeverity.CRITICAL,
        confidence=0.92,
    ))

    # Testing practices
    store.save(Practice(
        id="test-001",
        category=PracticeCategory.TESTING,
        title="Write regression test before fixing bug",
        practice="First write a test that reproduces the bug, then fix it",
        why="Ensures the bug is actually fixed and doesn't regress",
        context_triggers=["bug", "fix", "error", "broken"],
        tags=["testing", "bugfix"],
        confidence=0.88,
    ))

    # Code structure
    store.save(Practice(
        id="code-001",
        category=PracticeCategory.CODE_STRUCTURE,
        title="Single responsibility principle",
        practice="Each function should do one thing and do it well",
        why="Improves readability, testability, and maintainability",
        context_triggers=[],
        tags=["code-quality"],
        confidence=0.85,
    ))

    # Practice with preventive warning (learned from failure)
    store.save(Practice(
        id="prev-001",
        category=PracticeCategory.API_DESIGN,
        title="Idempotent payment endpoints",
        practice="All payment endpoints must accept an idempotency key",
        why="Prevents duplicate charges on retry",
        context_triggers=["payment", "checkout", "charge", "stripe"],
        tags=["api", "payment"],
        severity=PracticeSeverity.CRITICAL,
        confidence=0.97,
        related_failure_ids=["journey-042", "journey-067"],
        prevents=["duplicate-charge-pattern"],
    ))

    return store


class TestInjectionDepth:
    def test_short_prompt_minimal(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("fix typo")
            assert result.depth == InjectionDepth.MINIMAL

    def test_moderate_prompt(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Fix the login error on mobile",
                prompt_type=PromptType.BUGFIX,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Fix the login error on mobile", analysis)
            assert result.depth == InjectionDepth.MODERATE

    def test_complex_feature_deep(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add payment processing with Stripe",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
                identified_scope=["src/payments/", "src/api/checkout.py", "src/models/order.py"],
                suggested_constraints=["PCI compliance", "Idempotency", "Webhook handling"],
            )
            result = injector.inject(
                "Add payment processing with Stripe including checkout flow and webhooks",
                analysis,
            )
            assert result.depth == InjectionDepth.DEEP

    def test_question_minimal(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="How does the auth system work?",
                prompt_type=PromptType.QUESTION,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("How does the auth system work?", analysis)
            assert result.depth == InjectionDepth.MINIMAL


class TestTriggerMatching:
    def test_matches_single_word_trigger(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add search functionality to the products page",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
                identified_scope=["src/pages/products.tsx", "src/api/search.ts"],
            )
            result = injector.inject("Add search functionality to the products page", analysis)
            matched_ids = {p.id for p in result.practices}
            assert "perf-001" in matched_ids  # "search" trigger
            assert "perf-002" in matched_ids  # "search" trigger

    def test_matches_multi_word_trigger(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add a search api endpoint for filtering",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
                identified_scope=["src/api/search.ts", "src/routes.ts"],
            )
            result = injector.inject("Add a search api endpoint for filtering", analysis)
            matched_ids = {p.id for p in result.practices}
            assert "perf-001" in matched_ids  # "search api" multi-word trigger

    def test_matches_auth_triggers(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("Implement JWT auth for the API")
            matched_ids = {p.id for p in result.practices}
            assert "sec-002" in matched_ids  # "jwt" and "auth" triggers

    def test_no_match_returns_category_based(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            # No trigger keywords, but it's a feature
            analysis = PromptAnalysis(
                original_prompt="Add a new dashboard widget",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Add a new dashboard widget", analysis)
            # Should still get practices from category matching
            assert len(result.practices) > 0


class TestCategoryMatching:
    def test_bugfix_gets_testing_practices(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Fix the broken login",
                prompt_type=PromptType.BUGFIX,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Fix the broken login", analysis)

            categories = {p.category for p in result.practices}
            assert PracticeCategory.TESTING in categories

    def test_feature_gets_security_practices(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add user registration form",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Add user registration form with input fields", analysis)
            categories = {p.category for p in result.practices}
            # Feature should include security practices
            assert PracticeCategory.SECURITY in categories


class TestPreventiveWarnings:
    def test_payment_trigger_generates_warning(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("Add payment checkout with Stripe")
            assert len(result.preventive_warnings) > 0

            warning = result.preventive_warnings[0]
            assert "failure" in warning.related_failure_summary.lower()
            assert warning.practice.id == "prev-001"

    def test_no_warning_for_unrelated_prompt(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("Update the README file")
            assert len(result.preventive_warnings) == 0


class TestTestingGuidance:
    def test_feature_gets_testing_guidance(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add search",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Add search to the products page", analysis)
            assert "unit tests" in result.testing_guidance.lower()
            assert "integration test" in result.testing_guidance.lower()

    def test_bugfix_gets_regression_guidance(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Fix the login bug",
                prompt_type=PromptType.BUGFIX,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Fix the login bug", analysis)
            assert "regression test" in result.testing_guidance.lower()

    def test_refactor_gets_existing_test_guidance(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Refactor the user module",
                prompt_type=PromptType.REFACTOR,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Refactor the user module", analysis)
            assert "existing tests" in result.testing_guidance.lower()

    def test_question_gets_no_testing_guidance(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="How does auth work?",
                prompt_type=PromptType.QUESTION,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("How does auth work?", analysis)
            assert result.testing_guidance == ""


class TestSeverityOrdering:
    def test_critical_practices_come_first(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            # This prompt triggers both critical (sec-001, sec-002) and recommended practices
            result = injector.inject(
                "Add a form with user input and authentication using JWT tokens"
            )

            if len(result.practices) >= 2:
                critical_indices = [
                    i for i, p in enumerate(result.practices)
                    if p.severity == PracticeSeverity.CRITICAL
                ]
                recommended_indices = [
                    i for i, p in enumerate(result.practices)
                    if p.severity == PracticeSeverity.RECOMMENDED
                ]

                if critical_indices and recommended_indices:
                    assert max(critical_indices) < min(recommended_indices), (
                        "Critical practices should appear before recommended ones"
                    )


class TestMaxPracticesLimit:
    def test_minimal_depth_limits_to_2(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("fix typo")
            assert len(result.practices) <= 2

    def test_moderate_depth_limits_to_5(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Fix the login authentication error",
                prompt_type=PromptType.BUGFIX,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Fix the login authentication error", analysis)
            assert len(result.practices) <= 5


class TestFormatInjection:
    def test_empty_result_returns_empty(self):
        from codecradle.pillars.p02_context_injector import InjectionResult

        result = InjectionResult()
        assert format_injection(result) == ""

    def test_formats_practices(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add search to the products page",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
                identified_scope=["src/pages/products.tsx", "src/api/search.ts"],
            )
            result = injector.inject("Add search to the products page", analysis)
            formatted = format_injection(result)

            assert "[CodeCradle Context Injection]" in formatted
            assert "Debounce" in formatted  # Should include search-related practice

    def test_formats_preventive_warnings(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("Add payment checkout flow with Stripe")
            formatted = format_injection(result)

            assert "PREVENTIVE WARNING" in formatted
            assert "Idempotent" in formatted or "idempotency" in formatted.lower()

    def test_formats_testing_guidance(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            analysis = PromptAnalysis(
                original_prompt="Add search",
                prompt_type=PromptType.FEATURE,
                clarity=ClarityLevel.CLEAR,
            )
            result = injector.inject("Add search to the products page", analysis)
            formatted = format_injection(result)

            assert "Testing guidance" in formatted

    def test_critical_practices_show_why(self):
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            injector = ContextInjector(store=store)

            result = injector.inject("Add user input form for registration")
            formatted = format_injection(result)

            # Critical practices should include "Why:" in output
            if any(p.severity == PracticeSeverity.CRITICAL for p in result.practices):
                assert "Why:" in formatted


class TestEmptyBank:
    def test_empty_bank_returns_no_content(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))  # Empty store
            injector = ContextInjector(store=store)

            result = injector.inject("Add a feature")
            assert not result.has_content

    def test_empty_bank_formats_to_empty_string(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))
            injector = ContextInjector(store=store)

            result = injector.inject("Add a feature")
            assert format_injection(result) == ""


class TestHookIntegration:
    def test_hook_with_populated_bank(self):
        """Test that the hook handler integrates P2 correctly."""
        with TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)

            # Verify the store has practices
            assert len(store.list_all()) > 0

            # Create an injector and run it
            injector = ContextInjector(store=store)
            result = injector.inject("Add search functionality to the app")
            formatted = format_injection(result)

            # Should produce non-empty context
            assert len(formatted) > 0
            assert "CodeCradle" in formatted
