"""Tests for Pillar 8: Rollback Checkpoints."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from codecradle.pillars.p08_rollback import (
    Checkpoint,
    CheckpointManager,
    CheckpointOutcome,
    format_checkpoint,
    format_checkpoint_list,
)


def _init_git_repo(tmpdir: str) -> Path:
    """Initialize a git repo with an initial commit in tmpdir."""
    root = Path(tmpdir)
    subprocess.run(["git", "init"], cwd=str(root), capture_output=True, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@test.com"],
        cwd=str(root), capture_output=True, check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(root), capture_output=True, check=True,
    )
    # Create initial commit
    (root / "README.md").write_text("# Test\n")
    subprocess.run(["git", "add", "."], cwd=str(root), capture_output=True, check=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"],
        cwd=str(root), capture_output=True, check=True,
    )
    return root


class TestCheckpointDataclass:
    def test_to_dict(self):
        cp = Checkpoint(
            id="cp-001",
            head_sha="abc123",
            stash_sha="",
            timestamp="2025-01-01T00:00:00",
            prompt_summary="test prompt",
        )
        d = cp.to_dict()
        assert d["id"] == "cp-001"
        assert d["head_sha"] == "abc123"
        assert d["outcome"] == "pending"

    def test_from_dict(self):
        data = {
            "id": "cp-002",
            "head_sha": "def456",
            "stash_sha": "ghi789",
            "timestamp": "2025-01-01T00:00:00",
            "prompt_summary": "another prompt",
            "outcome": "success",
            "files_at_checkpoint": 3,
        }
        cp = Checkpoint.from_dict(data)
        assert cp.id == "cp-002"
        assert cp.outcome == "success"
        assert cp.files_at_checkpoint == 3

    def test_from_dict_ignores_extra_keys(self):
        data = {
            "id": "cp-003",
            "head_sha": "x",
            "stash_sha": "",
            "timestamp": "2025-01-01T00:00:00",
            "prompt_summary": "",
            "extra_field": "should be ignored",
        }
        cp = Checkpoint.from_dict(data)
        assert cp.id == "cp-003"

    def test_roundtrip(self):
        cp = Checkpoint(
            id="cp-010",
            head_sha="abc",
            stash_sha="def",
            timestamp="2025-06-15T12:00:00",
            prompt_summary="roundtrip test",
            outcome="failure",
            files_at_checkpoint=5,
        )
        restored = Checkpoint.from_dict(cp.to_dict())
        assert restored.id == cp.id
        assert restored.outcome == cp.outcome
        assert restored.files_at_checkpoint == cp.files_at_checkpoint


class TestCheckpointManager:
    def test_create_checkpoint_in_git_repo(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            cp = manager.create(prompt="Fix the login bug")
            assert cp is not None
            assert cp.id == "cp-001"
            assert cp.head_sha != ""
            assert cp.prompt_summary == "Fix the login bug"
            assert cp.outcome == "pending"

    def test_create_returns_none_outside_git(self):
        with TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(Path(tmpdir))
            cp = manager.create(prompt="test")
            assert cp is None

    def test_sequential_ids(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            cp1 = manager.create(prompt="first")
            cp2 = manager.create(prompt="second")
            cp3 = manager.create(prompt="third")

            assert cp1.id == "cp-001"
            assert cp2.id == "cp-002"
            assert cp3.id == "cp-003"

    def test_checkpoint_captures_dirty_count(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            # Create uncommitted changes
            (root / "new_file.py").write_text("print('hello')\n")
            (root / "README.md").write_text("# Modified\n")

            manager = CheckpointManager(root)
            cp = manager.create(prompt="test dirty")

            assert cp is not None
            assert cp.files_at_checkpoint >= 1

    def test_prompt_summary_truncated(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            long_prompt = "x" * 200
            cp = manager.create(prompt=long_prompt)
            assert len(cp.prompt_summary) == 100

    def test_list_checkpoints_newest_first(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="first")
            manager.create(prompt="second")
            manager.create(prompt="third")

            checkpoints = manager.list_checkpoints()
            assert len(checkpoints) == 3
            assert checkpoints[0].id == "cp-003"
            assert checkpoints[2].id == "cp-001"

    def test_list_checkpoints_with_limit(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            for i in range(5):
                manager.create(prompt=f"prompt {i}")

            checkpoints = manager.list_checkpoints(limit=2)
            assert len(checkpoints) == 2
            assert checkpoints[0].id == "cp-005"

    def test_get_checkpoint(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="first")
            manager.create(prompt="second")

            cp = manager.get("cp-001")
            assert cp is not None
            assert cp.prompt_summary == "first"

            assert manager.get("cp-999") is None

    def test_update_outcome(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="test")
            assert manager.update_outcome("cp-001", CheckpointOutcome.SUCCESS)

            cp = manager.get("cp-001")
            assert cp.outcome == "success"

    def test_update_outcome_nonexistent(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            assert not manager.update_outcome("cp-999", CheckpointOutcome.SUCCESS)

    def test_mark_latest_success(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="first")
            manager.create(prompt="second")

            assert manager.mark_latest_success()

            # Latest (cp-002) should be success, cp-001 still pending
            assert manager.get("cp-002").outcome == "success"
            assert manager.get("cp-001").outcome == "pending"

    def test_mark_latest_failure(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="will fail")
            assert manager.mark_latest_failure()
            assert manager.get("cp-001").outcome == "failure"

    def test_mark_latest_skips_non_pending(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="first")
            manager.create(prompt="second")
            manager.update_outcome("cp-002", CheckpointOutcome.SUCCESS)

            # Now mark_latest should target cp-001 (the remaining pending)
            assert manager.mark_latest_success()
            assert manager.get("cp-001").outcome == "success"

    def test_mark_latest_returns_false_when_none_pending(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="done")
            manager.update_outcome("cp-001", CheckpointOutcome.SUCCESS)

            assert not manager.mark_latest_success()

    def test_cleanup_removes_old(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            for i in range(10):
                manager.create(prompt=f"prompt {i}")

            removed = manager.cleanup(keep=3)
            assert removed == 7

            remaining = manager.list_checkpoints()
            assert len(remaining) == 3
            # Should keep the newest
            assert remaining[0].id == "cp-010"

    def test_cleanup_no_op_when_under_limit(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="only one")
            assert manager.cleanup(keep=50) == 0

    def test_storage_persists(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)

            # Create with one manager instance
            manager1 = CheckpointManager(root)
            manager1.create(prompt="persisted")

            # Load with a fresh instance
            manager2 = CheckpointManager(root)
            checkpoints = manager2.list_checkpoints()
            assert len(checkpoints) == 1
            assert checkpoints[0].prompt_summary == "persisted"


class TestRollback:
    def test_rollback_restores_head(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            # Create checkpoint at initial state
            cp = manager.create(prompt="before changes")
            original_sha = cp.head_sha

            # Make a new commit
            (root / "new.py").write_text("print('new')\n")
            subprocess.run(["git", "add", "."], cwd=str(root), capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "new commit"],
                cwd=str(root), capture_output=True,
            )

            # Verify HEAD changed
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(root), capture_output=True, text=True,
            )
            assert result.stdout.strip() != original_sha

            # Rollback
            success, msg = manager.rollback("cp-001")
            assert success
            assert "Successfully rolled back" in msg

            # Verify HEAD is restored
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(root), capture_output=True, text=True,
            )
            assert result.stdout.strip() == original_sha

    def test_rollback_nonexistent_checkpoint(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            success, msg = manager.rollback("cp-999")
            assert not success
            assert "not found" in msg

    def test_rollback_marks_outcome(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="will rollback")
            success, _ = manager.rollback("cp-001")
            assert success

            cp = manager.get("cp-001")
            assert cp.outcome == "rolled_back"

    def test_rollback_creates_backup(self):
        with TemporaryDirectory() as tmpdir:
            root = _init_git_repo(tmpdir)
            manager = CheckpointManager(root)

            manager.create(prompt="original")

            # Rollback should create an auto-backup
            manager.rollback("cp-001")

            checkpoints = manager.list_checkpoints()
            backups = [cp for cp in checkpoints if "auto-backup" in cp.prompt_summary]
            assert len(backups) == 1


class TestFormatting:
    def test_format_checkpoint(self):
        cp = Checkpoint(
            id="cp-005",
            head_sha="abc123",
            stash_sha="",
            timestamp="2025-01-15T10:30:00+00:00",
            prompt_summary="Fix auth bug",
            outcome="success",
            files_at_checkpoint=0,
        )
        formatted = format_checkpoint(cp)
        assert "cp-005" in formatted
        assert "OK" in formatted
        assert "Fix auth bug" in formatted

    def test_format_checkpoint_with_dirty(self):
        cp = Checkpoint(
            id="cp-003",
            head_sha="x",
            stash_sha="y",
            timestamp="2025-01-15T10:30:00+00:00",
            prompt_summary="Refactor",
            outcome="pending",
            files_at_checkpoint=4,
        )
        formatted = format_checkpoint(cp)
        assert "4 dirty" in formatted
        assert "..." in formatted

    def test_format_checkpoint_failure(self):
        cp = Checkpoint(
            id="cp-007",
            head_sha="x",
            stash_sha="",
            timestamp="2025-01-15T10:30:00+00:00",
            prompt_summary="Bad change",
            outcome="failure",
        )
        formatted = format_checkpoint(cp)
        assert "FAIL" in formatted

    def test_format_checkpoint_rolled_back(self):
        cp = Checkpoint(
            id="cp-008",
            head_sha="x",
            stash_sha="",
            timestamp="2025-01-15T10:30:00+00:00",
            prompt_summary="Rolled back",
            outcome="rolled_back",
        )
        formatted = format_checkpoint(cp)
        assert "<<" in formatted

    def test_format_empty_list(self):
        result = format_checkpoint_list([])
        assert "No checkpoints" in result

    def test_format_checkpoint_list(self):
        checkpoints = [
            Checkpoint(
                id=f"cp-{i:03d}",
                head_sha="x",
                stash_sha="",
                timestamp="2025-01-15T10:30:00",
                prompt_summary=f"prompt {i}",
            )
            for i in range(1, 4)
        ]
        formatted = format_checkpoint_list(checkpoints)
        assert "Checkpoints (newest first)" in formatted
        assert "cp-001" in formatted
        assert "cp-003" in formatted

    def test_format_no_prompt(self):
        cp = Checkpoint(
            id="cp-001",
            head_sha="x",
            stash_sha="",
            timestamp="2025-01-15T10:30:00",
            prompt_summary="",
        )
        formatted = format_checkpoint(cp)
        assert "(no prompt)" in formatted
