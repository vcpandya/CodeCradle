"""Tests for Pillar 9: Confidence Scoring."""

from codecradle.pillars.p09_confidence import (
    ChangeProfile,
    ConfidenceScore,
    RiskLevel,
    compute_confidence,
    format_confidence,
)


class TestNoChanges:
    def test_no_files_full_confidence(self):
        profile = ChangeProfile()
        score = compute_confidence(profile)
        assert score.score == 1.0
        assert score.risk_level == RiskLevel.LOW
        assert score.review_depth == "light"


class TestFileCountImpact:
    def test_small_change_high_confidence(self):
        profile = ChangeProfile(changed_files=["src/utils.py"])
        score = compute_confidence(profile)
        assert score.score >= 0.8

    def test_moderate_change_reduces_confidence(self):
        profile = ChangeProfile(changed_files=[f"src/file{i}.py" for i in range(7)])
        score = compute_confidence(profile)
        assert score.score < 1.0
        assert any("-0.10" in f for f in score.factors)

    def test_large_change_significantly_reduces(self):
        profile = ChangeProfile(changed_files=[f"src/file{i}.py" for i in range(12)])
        score = compute_confidence(profile)
        assert score.score < 0.9
        assert any("-0.20" in f for f in score.factors)


class TestCriticalPaths:
    def test_auth_file_reduces_confidence(self):
        profile = ChangeProfile(changed_files=["src/auth/login.py"])
        score = compute_confidence(profile)
        assert "src/auth/login.py" in score.critical_paths_touched
        assert score.score < 1.0

    def test_payment_file_reduces_confidence(self):
        profile = ChangeProfile(changed_files=["src/payment/stripe_handler.py"])
        score = compute_confidence(profile)
        assert score.critical_paths_touched
        assert score.score < 1.0

    def test_migration_file_reduces_confidence(self):
        profile = ChangeProfile(changed_files=["db/migration_add_users.py"])
        score = compute_confidence(profile)
        assert score.critical_paths_touched

    def test_non_critical_file_no_penalty(self):
        profile = ChangeProfile(changed_files=["src/utils/formatting.py"])
        score = compute_confidence(profile)
        assert not score.critical_paths_touched


class TestLinesChanged:
    def test_large_diff_reduces_confidence(self):
        profile = ChangeProfile(
            changed_files=["src/big_file.py"],
            lines_added=400,
            lines_removed=200,
        )
        score = compute_confidence(profile)
        assert any("Large diff" in f for f in score.factors)

    def test_moderate_diff(self):
        profile = ChangeProfile(
            changed_files=["src/file.py"],
            lines_added=150,
            lines_removed=100,
        )
        score = compute_confidence(profile)
        assert any("Moderate diff" in f for f in score.factors)


class TestFileDeletions:
    def test_deleted_files_reduce_confidence(self):
        profile = ChangeProfile(
            deleted_files=["src/old_module.py", "src/deprecated.py"],
        )
        score = compute_confidence(profile)
        assert any("Deleted" in f for f in score.factors)
        assert score.score < 1.0


class TestComplexityPatterns:
    def test_create_table_in_diff(self):
        profile = ChangeProfile(
            changed_files=["db/schema.py"],
            diff_content="+CREATE TABLE users (id INT PRIMARY KEY);",
        )
        score = compute_confidence(profile)
        assert score.complexity_signals

    def test_env_in_diff(self):
        profile = ChangeProfile(
            changed_files=["config.py"],
            diff_content="+API_KEY = os.environ.get('.env')",
        )
        score = compute_confidence(profile)
        assert score.complexity_signals


class TestLowRiskBoost:
    def test_only_docs_get_boost(self):
        profile = ChangeProfile(
            changed_files=["README.md", "CHANGELOG.md"],
        )
        score = compute_confidence(profile)
        assert any("+0.15" in f for f in score.factors)
        assert score.score > 0.9

    def test_only_tests_get_boost(self):
        profile = ChangeProfile(
            changed_files=["tests/test_auth.py", "tests/test_utils.py"],
        )
        score = compute_confidence(profile)
        assert any("low-risk" in f for f in score.factors)

    def test_mixed_files_no_boost(self):
        profile = ChangeProfile(
            changed_files=["src/auth.py", "README.md"],
        )
        score = compute_confidence(profile)
        assert not any("+0.15" in f for f in score.factors)


class TestRiskLevels:
    def test_high_risk_triggers_deep_review(self):
        profile = ChangeProfile(
            changed_files=[f"src/auth/file{i}.py" for i in range(8)],
            lines_added=600,
            lines_removed=200,
            diff_content="+password = 'hardcoded'\n+CREATE TABLE sessions",
        )
        score = compute_confidence(profile)
        assert score.risk_level == RiskLevel.HIGH
        assert score.review_depth == "deep"

    def test_medium_risk(self):
        profile = ChangeProfile(
            changed_files=["src/auth/login.py", "src/api/users.py", "src/payment/checkout.py"],
            lines_added=250,
            lines_removed=100,
        )
        score = compute_confidence(profile)
        assert score.risk_level in (RiskLevel.MEDIUM, RiskLevel.HIGH)

    def test_low_risk(self):
        profile = ChangeProfile(
            changed_files=["src/utils/format.py"],
            lines_added=10,
            lines_removed=5,
        )
        score = compute_confidence(profile)
        assert score.risk_level == RiskLevel.LOW


class TestFormatConfidence:
    def test_formats_score_and_level(self):
        score = ConfidenceScore(
            score=0.65,
            risk_level=RiskLevel.MEDIUM,
            factors=["Moderate change: 6 files affected (-0.10)"],
            critical_paths_touched=["src/auth/login.py"],
        )
        formatted = format_confidence(score)
        assert "0.65" in formatted
        assert "MEDIUM" in formatted
        assert "standard review" in formatted
        assert "src/auth/login.py" in formatted
