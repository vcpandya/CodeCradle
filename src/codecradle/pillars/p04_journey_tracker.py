"""Pillar 4: Journey Tracker — Record every interaction cycle.

Each "journey" captures one prompt→response cycle:
- The user's prompt
- Files changed during the interaction
- Review findings (from P3)
- Outcome (success, failure, blocked)
- Confidence score (from P9)
- Timestamp and session info

Journeys are stored in .codecradle/journeys.json for local analysis.
The Learning Engine (P5) consumes this data to extract patterns.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


class JourneyOutcome:
    SUCCESS = "success"
    FAILURE = "failure"
    BLOCKED = "blocked"
    PENDING = "pending"


@dataclass
class JourneyEntry:
    """A single interaction journey."""

    id: str
    prompt_summary: str
    timestamp: str
    outcome: str = JourneyOutcome.PENDING
    session_id: str = ""

    # What changed
    files_changed: list[str] = field(default_factory=list)
    files_created: list[str] = field(default_factory=list)
    files_deleted: list[str] = field(default_factory=list)
    lines_added: int = 0
    lines_removed: int = 0

    # Review results
    review_findings: list[dict] = field(default_factory=list)
    blocker_count: int = 0
    warning_count: int = 0

    # Confidence
    confidence_score: float = 0.0
    risk_level: str = ""

    # Practices that were injected for this interaction
    injected_practice_ids: list[str] = field(default_factory=list)

    # Error info if failed
    error_summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "JourneyEntry":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class JourneyStore:
    """Manages journey entries in local storage."""

    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.storage_file = storage_dir / "journeys.json"

    def _load(self) -> list[JourneyEntry]:
        if not self.storage_file.exists():
            return []
        try:
            data = json.loads(self.storage_file.read_text(encoding="utf-8"))
            return [JourneyEntry.from_dict(j) for j in data]
        except (json.JSONDecodeError, KeyError):
            return []

    def _save(self, entries: list[JourneyEntry]) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.storage_file.write_text(
            json.dumps([e.to_dict() for e in entries], indent=2),
            encoding="utf-8",
        )

    def _next_id(self, entries: list[JourneyEntry]) -> str:
        if not entries:
            return "j-001"
        last_num = max(int(e.id.split("-")[1]) for e in entries)
        return f"j-{last_num + 1:03d}"

    def start_journey(self, prompt: str, session_id: str = "") -> JourneyEntry:
        """Start a new journey entry when a prompt is submitted."""
        entries = self._load()
        j_id = self._next_id(entries)

        entry = JourneyEntry(
            id=j_id,
            prompt_summary=prompt[:200].strip(),
            timestamp=datetime.now(timezone.utc).isoformat(),
            session_id=session_id,
        )

        entries.append(entry)
        self._save(entries)
        return entry

    def complete_journey(
        self,
        journey_id: str,
        outcome: str,
        files_changed: list[str] | None = None,
        files_created: list[str] | None = None,
        files_deleted: list[str] | None = None,
        lines_added: int = 0,
        lines_removed: int = 0,
        review_findings: list[dict] | None = None,
        blocker_count: int = 0,
        warning_count: int = 0,
        confidence_score: float = 0.0,
        risk_level: str = "",
        injected_practice_ids: list[str] | None = None,
        error_summary: str = "",
    ) -> bool:
        """Complete a journey with outcome data."""
        entries = self._load()
        for entry in entries:
            if entry.id == journey_id:
                entry.outcome = outcome
                entry.files_changed = files_changed or []
                entry.files_created = files_created or []
                entry.files_deleted = files_deleted or []
                entry.lines_added = lines_added
                entry.lines_removed = lines_removed
                entry.review_findings = review_findings or []
                entry.blocker_count = blocker_count
                entry.warning_count = warning_count
                entry.confidence_score = confidence_score
                entry.risk_level = risk_level
                entry.injected_practice_ids = injected_practice_ids or []
                entry.error_summary = error_summary
                self._save(entries)
                return True
        return False

    def get(self, journey_id: str) -> JourneyEntry | None:
        for entry in self._load():
            if entry.id == journey_id:
                return entry
        return None

    def get_latest(self) -> JourneyEntry | None:
        """Get the most recent journey entry."""
        entries = self._load()
        return entries[-1] if entries else None

    def get_latest_pending(self) -> JourneyEntry | None:
        """Get the most recent pending journey."""
        for entry in reversed(self._load()):
            if entry.outcome == JourneyOutcome.PENDING:
                return entry
        return None

    def list_journeys(
        self,
        limit: int = 50,
        outcome: str | None = None,
    ) -> list[JourneyEntry]:
        """List journeys, newest first. Optionally filter by outcome."""
        entries = self._load()
        if outcome:
            entries = [e for e in entries if e.outcome == outcome]
        return list(reversed(entries[-limit:]))

    def get_failures(self, limit: int = 20) -> list[JourneyEntry]:
        """Get recent failed journeys."""
        return self.list_journeys(limit=limit, outcome=JourneyOutcome.FAILURE)

    def get_successes(self, limit: int = 20) -> list[JourneyEntry]:
        """Get recent successful journeys."""
        return self.list_journeys(limit=limit, outcome=JourneyOutcome.SUCCESS)

    def stats(self) -> dict:
        """Compute journey statistics."""
        entries = self._load()
        if not entries:
            return {
                "total": 0,
                "success": 0,
                "failure": 0,
                "blocked": 0,
                "pending": 0,
                "success_rate": 0.0,
            }

        outcomes = [e.outcome for e in entries]
        success = outcomes.count(JourneyOutcome.SUCCESS)
        failure = outcomes.count(JourneyOutcome.FAILURE)
        total_resolved = success + failure

        return {
            "total": len(entries),
            "success": success,
            "failure": failure,
            "blocked": outcomes.count(JourneyOutcome.BLOCKED),
            "pending": outcomes.count(JourneyOutcome.PENDING),
            "success_rate": success / total_resolved if total_resolved > 0 else 0.0,
        }

    def cleanup(self, keep: int = 200) -> int:
        """Remove old entries beyond the keep limit."""
        entries = self._load()
        if len(entries) <= keep:
            return 0
        removed = len(entries) - keep
        self._save(entries[-keep:])
        return removed


def format_journey(entry: JourneyEntry) -> str:
    """Format a single journey entry for display."""
    outcome_markers = {
        "success": "OK",
        "failure": "FAIL",
        "blocked": "BLOCK",
        "pending": "...",
    }
    marker = outcome_markers.get(entry.outcome, "?")
    ts = entry.timestamp[:19].replace("T", " ")
    files = len(entry.files_changed) + len(entry.files_created) + len(entry.files_deleted)
    file_info = f" ({files} files)" if files else ""
    return f"  {entry.id} [{marker}] {ts}{file_info} — {entry.prompt_summary or '(no prompt)'}"


def format_journey_list(entries: list[JourneyEntry]) -> str:
    """Format a list of journeys for display."""
    if not entries:
        return "No journeys found."
    lines = ["Journeys (newest first):"]
    for entry in entries:
        lines.append(format_journey(entry))
    return "\n".join(lines)
