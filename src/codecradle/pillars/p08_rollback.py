"""Pillar 8: Rollback Checkpoints — Auto-snapshot before each interaction.

Creates lightweight checkpoints using git internals:
- Captures HEAD commit SHA (committed state)
- Captures working tree state via `git stash create` (uncommitted changes)
- Stores metadata (timestamp, prompt summary, outcome)

Rollback restores both committed and uncommitted state.

Checkpoint lifecycle:
1. UserPromptSubmit → create checkpoint (before Claude works)
2. Stop → label checkpoint with outcome (success/pending)
3. User signals → mark as success/failure
4. Rollback → restore to any checkpoint
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path


class CheckpointOutcome(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILURE = "failure"
    ROLLED_BACK = "rolled_back"


@dataclass
class Checkpoint:
    """A single rollback checkpoint."""

    id: str  # Sequential ID like "cp-001"
    head_sha: str  # Git HEAD at checkpoint time
    stash_sha: str  # Working tree snapshot SHA (empty if clean)
    timestamp: str  # ISO format
    prompt_summary: str  # First 100 chars of the user's prompt
    outcome: str = CheckpointOutcome.PENDING.value
    files_at_checkpoint: int = 0  # Number of uncommitted changes

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Checkpoint":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class CheckpointManager:
    """Manages rollback checkpoints for a project."""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.storage_dir = project_root / ".codecradle"
        self.storage_file = self.storage_dir / "checkpoints.json"

    def _run_git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """Run a git command in the project root."""
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            cwd=str(self.project_root),
            timeout=10,
            check=check,
        )

    def _load_checkpoints(self) -> list[Checkpoint]:
        """Load checkpoint history from disk."""
        if not self.storage_file.exists():
            return []
        data = json.loads(self.storage_file.read_text())
        return [Checkpoint.from_dict(cp) for cp in data]

    def _save_checkpoints(self, checkpoints: list[Checkpoint]) -> None:
        """Save checkpoint history to disk."""
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.storage_file.write_text(
            json.dumps([cp.to_dict() for cp in checkpoints], indent=2)
        )

    def _next_id(self, checkpoints: list[Checkpoint]) -> str:
        """Generate the next checkpoint ID."""
        if not checkpoints:
            return "cp-001"
        last_num = max(int(cp.id.split("-")[1]) for cp in checkpoints)
        return f"cp-{last_num + 1:03d}"

    def _is_git_repo(self) -> bool:
        """Check if the project root is a git repository."""
        result = self._run_git("rev-parse", "--is-inside-work-tree", check=False)
        return result.returncode == 0

    def _get_head_sha(self) -> str:
        """Get current HEAD commit SHA."""
        result = self._run_git("rev-parse", "HEAD", check=False)
        return result.stdout.strip() if result.returncode == 0 else ""

    def _get_dirty_file_count(self) -> int:
        """Count uncommitted changes (modified + untracked)."""
        result = self._run_git("status", "--porcelain", check=False)
        if result.returncode != 0:
            return 0
        lines = [l for l in result.stdout.strip().split("\n") if l.strip()]
        return len(lines)

    def _create_stash_snapshot(self) -> str:
        """Create a stash snapshot without modifying working tree.

        `git stash create` creates a stash commit but doesn't actually stash.
        Returns the SHA if there are changes, empty string if clean.
        """
        # First, add untracked files to the index temporarily for the stash
        self._run_git("add", "--intent-to-add", "--all", check=False)

        result = self._run_git("stash", "create", "--include-untracked", check=False)
        sha = result.stdout.strip()

        # Reset the intent-to-add
        self._run_git("reset", check=False)

        return sha

    def create(self, prompt: str = "") -> Checkpoint | None:
        """Create a new checkpoint capturing the current state.

        Args:
            prompt: The user's prompt (for summary).

        Returns:
            The created Checkpoint, or None if not in a git repo.
        """
        if not self._is_git_repo():
            return None

        head_sha = self._get_head_sha()
        if not head_sha:
            return None

        stash_sha = self._create_stash_snapshot()
        dirty_count = self._get_dirty_file_count()

        checkpoints = self._load_checkpoints()
        cp_id = self._next_id(checkpoints)

        checkpoint = Checkpoint(
            id=cp_id,
            head_sha=head_sha,
            stash_sha=stash_sha,
            timestamp=datetime.now(timezone.utc).isoformat(),
            prompt_summary=prompt[:100].strip(),
            files_at_checkpoint=dirty_count,
        )

        checkpoints.append(checkpoint)
        self._save_checkpoints(checkpoints)

        return checkpoint

    def list_checkpoints(self, limit: int = 20) -> list[Checkpoint]:
        """List recent checkpoints, newest first."""
        checkpoints = self._load_checkpoints()
        return list(reversed(checkpoints[-limit:]))

    def get(self, checkpoint_id: str) -> Checkpoint | None:
        """Get a specific checkpoint by ID."""
        for cp in self._load_checkpoints():
            if cp.id == checkpoint_id:
                return cp
        return None

    def update_outcome(self, checkpoint_id: str, outcome: CheckpointOutcome) -> bool:
        """Update the outcome of a checkpoint."""
        checkpoints = self._load_checkpoints()
        for cp in checkpoints:
            if cp.id == checkpoint_id:
                cp.outcome = outcome.value
                self._save_checkpoints(checkpoints)
                return True
        return False

    def rollback(self, checkpoint_id: str) -> tuple[bool, str]:
        """Rollback to a specific checkpoint.

        Restores both the commit state and working tree state.

        Returns:
            (success, message) tuple.
        """
        checkpoint = self.get(checkpoint_id)
        if checkpoint is None:
            return False, f"Checkpoint '{checkpoint_id}' not found"

        if not self._is_git_repo():
            return False, "Not a git repository"

        # Safety: create a backup checkpoint of current state before rollback
        backup = self.create(prompt=f"[auto-backup before rollback to {checkpoint_id}]")

        try:
            # Step 1: Reset to the checkpoint's HEAD
            result = self._run_git("reset", "--hard", checkpoint.head_sha, check=False)
            if result.returncode != 0:
                return False, f"Failed to reset HEAD: {result.stderr.strip()}"

            # Step 2: Apply the stashed working tree if it existed
            if checkpoint.stash_sha:
                result = self._run_git(
                    "stash", "apply", checkpoint.stash_sha, check=False
                )
                if result.returncode != 0:
                    # Non-fatal — HEAD is already restored
                    return True, (
                        f"Rolled back to {checkpoint_id} (HEAD restored). "
                        f"Warning: could not restore uncommitted changes: {result.stderr.strip()}"
                    )

            # Mark the checkpoint as rolled back
            self.update_outcome(checkpoint_id, CheckpointOutcome.ROLLED_BACK)
            if backup:
                self.update_outcome(backup.id, CheckpointOutcome.ROLLED_BACK)

            return True, f"Successfully rolled back to {checkpoint_id}"

        except subprocess.SubprocessError as e:
            return False, f"Rollback failed: {e}"

    def mark_latest_success(self) -> bool:
        """Mark the most recent pending checkpoint as success."""
        checkpoints = self._load_checkpoints()
        for cp in reversed(checkpoints):
            if cp.outcome == CheckpointOutcome.PENDING.value:
                cp.outcome = CheckpointOutcome.SUCCESS.value
                self._save_checkpoints(checkpoints)
                return True
        return False

    def mark_latest_failure(self) -> bool:
        """Mark the most recent pending checkpoint as failure."""
        checkpoints = self._load_checkpoints()
        for cp in reversed(checkpoints):
            if cp.outcome == CheckpointOutcome.PENDING.value:
                cp.outcome = CheckpointOutcome.FAILURE.value
                self._save_checkpoints(checkpoints)
                return True
        return False

    def cleanup(self, keep: int = 50) -> int:
        """Remove old checkpoints beyond the keep limit. Returns count removed."""
        checkpoints = self._load_checkpoints()
        if len(checkpoints) <= keep:
            return 0
        removed = len(checkpoints) - keep
        self._save_checkpoints(checkpoints[-keep:])
        return removed


def format_checkpoint(cp: Checkpoint) -> str:
    """Format a single checkpoint for display."""
    outcome_markers = {
        "pending": "...",
        "success": "OK",
        "failure": "FAIL",
        "rolled_back": "<<",
    }
    marker = outcome_markers.get(cp.outcome, "?")
    ts = cp.timestamp[:19].replace("T", " ")
    dirty = f" ({cp.files_at_checkpoint} dirty)" if cp.files_at_checkpoint else ""
    return f"  {cp.id} [{marker}] {ts}{dirty} — {cp.prompt_summary or '(no prompt)'}"


def format_checkpoint_list(checkpoints: list[Checkpoint]) -> str:
    """Format a list of checkpoints for display."""
    if not checkpoints:
        return "No checkpoints found."

    lines = ["Checkpoints (newest first):"]
    for cp in checkpoints:
        lines.append(format_checkpoint(cp))
    return "\n".join(lines)
