"""Tests for Pillar 4: Journey Tracker."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p04_journey_tracker import (
    JourneyEntry,
    JourneyOutcome,
    JourneyStore,
    format_journey,
    format_journey_list,
)


class TestJourneyEntry:
    def test_to_dict(self):
        entry = JourneyEntry(
            id="j-001",
            prompt_summary="Fix login bug",
            timestamp="2025-01-01T00:00:00",
        )
        d = entry.to_dict()
        assert d["id"] == "j-001"
        assert d["outcome"] == "pending"

    def test_from_dict(self):
        data = {
            "id": "j-002",
            "prompt_summary": "Add auth",
            "timestamp": "2025-01-01T00:00:00",
            "outcome": "success",
            "files_changed": ["src/auth.py"],
            "blocker_count": 0,
            "warning_count": 1,
        }
        entry = JourneyEntry.from_dict(data)
        assert entry.id == "j-002"
        assert entry.outcome == "success"
        assert entry.files_changed == ["src/auth.py"]

    def test_from_dict_ignores_extra(self):
        data = {
            "id": "j-003",
            "prompt_summary": "test",
            "timestamp": "2025-01-01T00:00:00",
            "unknown": "ignored",
        }
        entry = JourneyEntry.from_dict(data)
        assert entry.id == "j-003"

    def test_roundtrip(self):
        entry = JourneyEntry(
            id="j-010",
            prompt_summary="Refactor utils",
            timestamp="2025-01-01T00:00:00",
            outcome="failure",
            files_changed=["src/utils.py"],
            confidence_score=0.6,
        )
        restored = JourneyEntry.from_dict(entry.to_dict())
        assert restored.outcome == "failure"
        assert restored.confidence_score == 0.6


class TestJourneyStore:
    def test_start_journey(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            entry = store.start_journey(prompt="Fix the bug")
            assert entry.id == "j-001"
            assert entry.prompt_summary == "Fix the bug"
            assert entry.outcome == JourneyOutcome.PENDING

    def test_sequential_ids(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            e1 = store.start_journey(prompt="first")
            e2 = store.start_journey(prompt="second")
            e3 = store.start_journey(prompt="third")
            assert e1.id == "j-001"
            assert e2.id == "j-002"
            assert e3.id == "j-003"

    def test_complete_journey(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            entry = store.start_journey(prompt="add feature")

            store.complete_journey(
                journey_id=entry.id,
                outcome=JourneyOutcome.SUCCESS,
                files_changed=["src/feature.py"],
                confidence_score=0.85,
                risk_level="low",
            )

            completed = store.get(entry.id)
            assert completed.outcome == JourneyOutcome.SUCCESS
            assert completed.files_changed == ["src/feature.py"]
            assert completed.confidence_score == 0.85

    def test_complete_nonexistent(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            assert not store.complete_journey("j-999", outcome="success")

    def test_get(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="first")
            store.start_journey(prompt="second")

            assert store.get("j-001").prompt_summary == "first"
            assert store.get("j-002").prompt_summary == "second"
            assert store.get("j-999") is None

    def test_get_latest(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="first")
            store.start_journey(prompt="last")

            latest = store.get_latest()
            assert latest.prompt_summary == "last"

    def test_get_latest_empty(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            assert store.get_latest() is None

    def test_get_latest_pending(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="done")
            store.complete_journey("j-001", outcome=JourneyOutcome.SUCCESS)
            store.start_journey(prompt="pending one")

            pending = store.get_latest_pending()
            assert pending.id == "j-002"

    def test_list_newest_first(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            for i in range(5):
                store.start_journey(prompt=f"prompt {i}")

            journeys = store.list_journeys()
            assert len(journeys) == 5
            assert journeys[0].id == "j-005"

    def test_list_filter_by_outcome(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="will succeed")
            store.complete_journey("j-001", outcome=JourneyOutcome.SUCCESS)
            store.start_journey(prompt="will fail")
            store.complete_journey("j-002", outcome=JourneyOutcome.FAILURE)
            store.start_journey(prompt="pending")

            successes = store.list_journeys(outcome=JourneyOutcome.SUCCESS)
            assert len(successes) == 1

            failures = store.list_journeys(outcome=JourneyOutcome.FAILURE)
            assert len(failures) == 1

    def test_get_failures(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="ok")
            store.complete_journey("j-001", outcome=JourneyOutcome.SUCCESS)
            store.start_journey(prompt="bad")
            store.complete_journey("j-002", outcome=JourneyOutcome.FAILURE)

            failures = store.get_failures()
            assert len(failures) == 1
            assert failures[0].outcome == JourneyOutcome.FAILURE

    def test_stats(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            store.start_journey(prompt="s1")
            store.complete_journey("j-001", outcome=JourneyOutcome.SUCCESS)
            store.start_journey(prompt="s2")
            store.complete_journey("j-002", outcome=JourneyOutcome.SUCCESS)
            store.start_journey(prompt="f1")
            store.complete_journey("j-003", outcome=JourneyOutcome.FAILURE)
            store.start_journey(prompt="p1")

            stats = store.stats()
            assert stats["total"] == 4
            assert stats["success"] == 2
            assert stats["failure"] == 1
            assert stats["pending"] == 1
            assert abs(stats["success_rate"] - 2 / 3) < 0.01

    def test_stats_empty(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            stats = store.stats()
            assert stats["total"] == 0
            assert stats["success_rate"] == 0.0

    def test_cleanup(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            for i in range(10):
                store.start_journey(prompt=f"j {i}")

            removed = store.cleanup(keep=3)
            assert removed == 7
            assert len(store.list_journeys()) == 3

    def test_prompt_truncation(self):
        with TemporaryDirectory() as tmpdir:
            store = JourneyStore(Path(tmpdir))
            long_prompt = "x" * 300
            entry = store.start_journey(prompt=long_prompt)
            assert len(entry.prompt_summary) == 200

    def test_persistence(self):
        with TemporaryDirectory() as tmpdir:
            store1 = JourneyStore(Path(tmpdir))
            store1.start_journey(prompt="persists")

            store2 = JourneyStore(Path(tmpdir))
            assert len(store2.list_journeys()) == 1


class TestFormatting:
    def test_format_journey_success(self):
        entry = JourneyEntry(
            id="j-005",
            prompt_summary="Add login",
            timestamp="2025-01-15T10:30:00",
            outcome="success",
            files_changed=["src/auth.py"],
        )
        formatted = format_journey(entry)
        assert "j-005" in formatted
        assert "OK" in formatted
        assert "Add login" in formatted
        assert "1 files" in formatted

    def test_format_journey_failure(self):
        entry = JourneyEntry(
            id="j-003",
            prompt_summary="Bad change",
            timestamp="2025-01-15T10:30:00",
            outcome="failure",
        )
        assert "FAIL" in format_journey(entry)

    def test_format_journey_blocked(self):
        entry = JourneyEntry(
            id="j-004",
            prompt_summary="Blocked",
            timestamp="2025-01-15T10:30:00",
            outcome="blocked",
        )
        assert "BLOCK" in format_journey(entry)

    def test_format_empty_list(self):
        assert "No journeys" in format_journey_list([])

    def test_format_list(self):
        entries = [
            JourneyEntry(
                id=f"j-{i:03d}",
                prompt_summary=f"prompt {i}",
                timestamp="2025-01-15T10:30:00",
            )
            for i in range(1, 4)
        ]
        formatted = format_journey_list(entries)
        assert "Journeys (newest first)" in formatted
        assert "j-001" in formatted
