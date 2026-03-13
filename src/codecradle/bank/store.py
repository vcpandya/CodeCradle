"""Best Practices Bank storage — CRUD operations backed by JSON files + LEANN vector index."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Practice, PracticeCategory


class PracticeStore:
    """Manages best practices persistence and retrieval."""

    def __init__(self, practices_dir: Path):
        self.practices_dir = practices_dir
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        for subdir in ["curated", "generated", "community", "learned"]:
            (self.practices_dir / subdir).mkdir(parents=True, exist_ok=True)

    def _practice_path(self, practice: Practice) -> Path:
        return (
            self.practices_dir
            / practice.source_type.value
            / f"{practice.category.value}_{practice.id}.json"
        )

    def save(self, practice: Practice) -> Path:
        """Save a practice to disk."""
        path = self._practice_path(practice)
        path.write_text(practice.model_dump_json(indent=2))
        return path

    def load(self, practice_id: str) -> Practice | None:
        """Load a practice by ID, searching across all source type directories."""
        for subdir in ["curated", "generated", "community", "learned"]:
            dir_path = self.practices_dir / subdir
            for file in dir_path.glob("*.json"):
                if practice_id in file.stem:
                    return Practice.model_validate_json(file.read_text())
        return None

    def list_all(self, category: PracticeCategory | None = None) -> list[Practice]:
        """List all practices, optionally filtered by category."""
        practices = []
        for subdir in ["curated", "generated", "community", "learned"]:
            dir_path = self.practices_dir / subdir
            for file in dir_path.glob("*.json"):
                practice = Practice.model_validate_json(file.read_text())
                if category is None or practice.category == category:
                    practices.append(practice)
        return sorted(practices, key=lambda p: p.confidence, reverse=True)

    def delete(self, practice_id: str) -> bool:
        """Delete a practice by ID."""
        for subdir in ["curated", "generated", "community", "learned"]:
            dir_path = self.practices_dir / subdir
            for file in dir_path.glob("*.json"):
                if practice_id in file.stem:
                    file.unlink()
                    return True
        return False

    def update(self, practice: Practice) -> Path:
        """Update an existing practice (deletes old, saves new)."""
        self.delete(practice.id)
        return self.save(practice)

    def find_by_triggers(self, keywords: list[str]) -> list[Practice]:
        """Find practices whose context_triggers match any of the given keywords."""
        keywords_lower = {k.lower() for k in keywords}
        matches = []
        for practice in self.list_all():
            triggers_lower = {t.lower() for t in practice.context_triggers}
            overlap = keywords_lower & triggers_lower
            if overlap:
                matches.append(practice)
        return matches

    def export_all(self) -> str:
        """Export all practices as a JSON array string."""
        return json.dumps(
            [p.model_dump(mode="json") for p in self.list_all()],
            indent=2,
        )

    def import_bulk(self, practices_json: str) -> int:
        """Import practices from a JSON array string. Returns count imported."""
        data = json.loads(practices_json)
        count = 0
        for item in data:
            practice = Practice.model_validate(item)
            self.save(practice)
            count += 1
        return count

    def stats(self) -> dict:
        """Get bank statistics."""
        all_practices = self.list_all()
        by_category: dict[str, int] = {}
        by_source: dict[str, int] = {}
        total_applied = 0
        total_success = 0

        for p in all_practices:
            by_category[p.category.value] = by_category.get(p.category.value, 0) + 1
            by_source[p.source_type.value] = by_source.get(p.source_type.value, 0) + 1
            total_applied += p.applied_count
            total_success += p.success_count

        return {
            "total_practices": len(all_practices),
            "by_category": by_category,
            "by_source": by_source,
            "total_applied": total_applied,
            "overall_success_rate": total_success / total_applied if total_applied > 0 else 0.0,
            "avg_confidence": (
                sum(p.confidence for p in all_practices) / len(all_practices)
                if all_practices
                else 0.0
            ),
        }
