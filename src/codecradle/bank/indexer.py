"""Practice Indexer — indexes best practices into LEANN for semantic retrieval."""

from __future__ import annotations

from .models import Practice
from .store import PracticeStore


class PracticeIndexer:
    """Indexes practices from the bank into the vector store for semantic search.

    Each practice is embedded as a composite text of its title, practice text,
    context triggers, and category — so semantic queries match on meaning,
    not just keywords.
    """

    def __init__(self, store: PracticeStore, vector_store):
        self.store = store
        self.vector_store = vector_store

    def build_searchable_text(self, practice: Practice) -> str:
        """Compose a search-optimized text representation of a practice."""
        parts = [
            f"Category: {practice.category.value}",
            f"Title: {practice.title}",
            f"Practice: {practice.practice}",
            f"Why: {practice.why}",
        ]

        if practice.context_triggers:
            parts.append(f"Triggers: {', '.join(practice.context_triggers)}")

        if practice.subcategory:
            parts.append(f"Subcategory: {practice.subcategory}")

        if practice.tags:
            parts.append(f"Tags: {', '.join(practice.tags)}")

        if practice.anti_pattern:
            parts.append(f"Anti-pattern: {practice.anti_pattern}")

        if practice.prevents:
            parts.append(f"Prevents failure patterns: {', '.join(practice.prevents)}")

        return "\n".join(parts)

    def build_metadata(self, practice: Practice) -> dict:
        """Build metadata dict for vector store storage."""
        return {
            "practice_id": practice.id,
            "category": practice.category.value,
            "subcategory": practice.subcategory,
            "title": practice.title,
            "severity": practice.severity.value,
            "source_type": practice.source_type.value,
            "confidence": practice.confidence,
            "applied_count": practice.applied_count,
            "tags": ",".join(practice.tags),
            "context_triggers": ",".join(practice.context_triggers),
        }

    def index_practice(self, practice: Practice) -> None:
        """Index a single practice into the vector store."""
        text = self.build_searchable_text(practice)
        metadata = self.build_metadata(practice)
        self.vector_store.add_documents(
            texts=[text],
            metadata=[metadata],
            collection="practices",
        )

    def index_all(self) -> int:
        """Index all practices from the store. Returns count indexed."""
        practices = self.store.list_all()
        if not practices:
            return 0

        texts = [self.build_searchable_text(p) for p in practices]
        metadata = [self.build_metadata(p) for p in practices]

        self.vector_store.add_documents(
            texts=texts,
            metadata=metadata,
            collection="practices",
        )
        return len(practices)

    def reindex(self) -> int:
        """Clear existing practice index and rebuild from scratch."""
        self.vector_store.delete_collection("practices")
        return self.index_all()
