"""Pillar 10: Context Intelligence — Save and re-inject compacted context.

Before context compaction, this pillar:
1. Extracts key decisions, constraints, and architectural notes
2. Identifies file paths and code patterns discussed
3. Saves structured context entries to local storage

On new prompts, it:
1. Retrieves context entries relevant to the current prompt
2. Injects them as additional context so Claude remembers prior decisions

Storage is file-based (.codecradle/context_store.json) — no external deps required.
Optionally enhanced with vector search if LEANN is available.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class ContextEntry:
    """A single saved context entry."""

    id: str
    content: str
    category: str  # "decision", "constraint", "architecture", "file_note", "error_fix"
    tags: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)
    timestamp: str = ""
    session_id: str = ""
    relevance_hits: int = 0  # How many times re-injected

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ContextEntry":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class ContextStore:
    """Manages saved context entries in local storage."""

    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.storage_file = storage_dir / "context_store.json"

    def _load(self) -> list[ContextEntry]:
        if not self.storage_file.exists():
            return []
        try:
            data = json.loads(self.storage_file.read_text(encoding="utf-8"))
            return [ContextEntry.from_dict(e) for e in data]
        except (json.JSONDecodeError, KeyError):
            return []

    def _save(self, entries: list[ContextEntry]) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.storage_file.write_text(
            json.dumps([e.to_dict() for e in entries], indent=2),
            encoding="utf-8",
        )

    def save_entry(self, entry: ContextEntry) -> None:
        """Save a context entry, deduplicating by content hash."""
        entries = self._load()

        # Deduplicate: skip if very similar content already exists
        new_hash = self._content_hash(entry.content)
        for existing in entries:
            if self._content_hash(existing.content) == new_hash:
                return  # Already saved

        entries.append(entry)
        self._save(entries)

    def save_entries(self, new_entries: list[ContextEntry]) -> int:
        """Save multiple entries, returns count of new entries added."""
        entries = self._load()
        existing_hashes = {self._content_hash(e.content) for e in entries}
        added = 0

        for entry in new_entries:
            h = self._content_hash(entry.content)
            if h not in existing_hashes:
                entries.append(entry)
                existing_hashes.add(h)
                added += 1

        if added > 0:
            self._save(entries)
        return added

    def retrieve(
        self,
        query: str,
        max_results: int = 5,
        category: str | None = None,
    ) -> list[ContextEntry]:
        """Retrieve context entries relevant to a query.

        Uses keyword matching against content, tags, and file paths.
        """
        entries = self._load()

        if category:
            entries = [e for e in entries if e.category == category]

        scored: list[tuple[float, ContextEntry]] = []
        query_words = set(query.lower().split())

        for entry in entries:
            score = self._relevance_score(entry, query_words)
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [entry for _, entry in scored[:max_results]]

    def list_all(self, limit: int = 50) -> list[ContextEntry]:
        """List all entries, newest first."""
        entries = self._load()
        return list(reversed(entries[-limit:]))

    def cleanup(self, keep: int = 100) -> int:
        """Remove old entries beyond the keep limit. Returns count removed."""
        entries = self._load()
        if len(entries) <= keep:
            return 0
        removed = len(entries) - keep
        self._save(entries[-keep:])
        return removed

    def _relevance_score(self, entry: ContextEntry, query_words: set[str]) -> float:
        """Compute relevance of an entry to query words."""
        score = 0.0

        # Content word overlap
        content_words = set(entry.content.lower().split())
        overlap = query_words & content_words
        if overlap:
            score += len(overlap) / max(len(query_words), 1)

        # Tag matches (higher weight)
        entry_tags = {t.lower() for t in entry.tags}
        tag_overlap = query_words & entry_tags
        score += len(tag_overlap) * 2.0

        # File path matches
        for fp in entry.file_paths:
            fp_parts = set(Path(fp).parts)
            fp_words = {p.lower() for p in fp_parts}
            if query_words & fp_words:
                score += 1.0

        return score

    @staticmethod
    def _content_hash(content: str) -> str:
        """Hash content for deduplication."""
        normalized = " ".join(content.lower().split())
        return hashlib.sha256(normalized.encode()).hexdigest()[:16]


class ContextExtractor:
    """Extracts key context from conversation text before compaction."""

    # Patterns that indicate decisions
    DECISION_PATTERNS = [
        r"(?:we(?:'ll| will| should| decided to| agreed to|'re going to))\s+(.{20,200}?)(?:\.|$)",
        r"(?:the (?:approach|plan|strategy|solution) is)\s+(.{20,200}?)(?:\.|$)",
        r"(?:(?:I|let's|we) chose)\s+(.{20,200}?)(?:\.|$)",
        r"(?:instead of .{10,100}?, (?:we|I|let's))\s+(.{20,200}?)(?:\.|$)",
    ]

    # Patterns that indicate constraints
    CONSTRAINT_PATTERNS = [
        r"(?:must|should|cannot|can't|don't|avoid|never|always)\s+(.{15,200}?)(?:\.|$)",
        r"(?:requirement|constraint|limitation):\s*(.{15,200}?)(?:\.|$)",
        r"(?:important|critical|note):\s*(.{15,200}?)(?:\.|$)",
    ]

    # Patterns for file/architecture notes
    FILE_NOTE_PATTERNS = [
        r"(?:the file|in)\s+([\w./\\-]+\.(?:py|js|ts|tsx|jsx|go|rs|java))\s+(.{10,150}?)(?:\.|$)",
    ]

    # Patterns for error fixes
    ERROR_FIX_PATTERNS = [
        r"(?:(?:the )?(?:fix|solution|workaround) (?:was|is))\s+(.{15,200}?)(?:\.|$)",
        r"(?:(?:error|bug|issue) (?:was |is )?(?:caused by|due to|because))\s+(.{15,200}?)(?:\.|$)",
    ]

    # File path extraction
    FILE_PATH_RE = re.compile(
        r"(?:^|\s)([\w./\\-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|json|toml|yaml|yml|md|sql))",
        re.MULTILINE,
    )

    def extract(
        self, text: str, session_id: str = ""
    ) -> list[ContextEntry]:
        """Extract key context entries from conversation text."""
        entries: list[ContextEntry] = []
        timestamp = datetime.now(timezone.utc).isoformat()

        # Extract decisions
        for pattern in self.DECISION_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE):
                content = match.group(1).strip()
                if self._is_meaningful(content):
                    entries.append(ContextEntry(
                        id=self._make_id(content),
                        content=content,
                        category="decision",
                        tags=self._extract_tags(content),
                        file_paths=self._extract_file_paths(content),
                        timestamp=timestamp,
                        session_id=session_id,
                    ))

        # Extract constraints
        for pattern in self.CONSTRAINT_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE):
                content = match.group(1).strip()
                if self._is_meaningful(content):
                    entries.append(ContextEntry(
                        id=self._make_id(content),
                        content=content,
                        category="constraint",
                        tags=self._extract_tags(content),
                        file_paths=self._extract_file_paths(content),
                        timestamp=timestamp,
                        session_id=session_id,
                    ))

        # Extract error fixes
        for pattern in self.ERROR_FIX_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE):
                content = match.group(1).strip()
                if self._is_meaningful(content):
                    entries.append(ContextEntry(
                        id=self._make_id(content),
                        content=content,
                        category="error_fix",
                        tags=self._extract_tags(content),
                        file_paths=self._extract_file_paths(content),
                        timestamp=timestamp,
                        session_id=session_id,
                    ))

        # Extract file-specific notes
        for pattern in self.FILE_NOTE_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE):
                file_path = match.group(1).strip()
                note = match.group(2).strip()
                if self._is_meaningful(note):
                    entries.append(ContextEntry(
                        id=self._make_id(note),
                        content=f"{file_path}: {note}",
                        category="file_note",
                        tags=self._extract_tags(note),
                        file_paths=[file_path],
                        timestamp=timestamp,
                        session_id=session_id,
                    ))

        return entries

    def _is_meaningful(self, text: str) -> bool:
        """Filter out noise — very short or generic content."""
        if len(text) < 15:
            return False
        # Filter pure code snippets
        if text.count("(") > 3 or text.count("{") > 3:
            return False
        return True

    def _extract_tags(self, text: str) -> list[str]:
        """Extract keyword tags from text."""
        tags = set()
        text_lower = text.lower()

        tag_keywords = {
            "auth": ["auth", "login", "session", "token", "jwt"],
            "api": ["api", "endpoint", "route", "rest", "graphql"],
            "database": ["database", "db", "sql", "query", "migration", "schema"],
            "security": ["security", "secret", "encrypt", "credential", "permission"],
            "testing": ["test", "spec", "mock", "fixture", "assert"],
            "performance": ["performance", "cache", "optimize", "latency", "slow"],
            "frontend": ["component", "react", "vue", "ui", "css", "render"],
            "backend": ["server", "handler", "middleware", "controller"],
            "config": ["config", "env", "setting", "variable"],
            "error": ["error", "bug", "fix", "crash", "exception"],
        }

        for tag, keywords in tag_keywords.items():
            if any(kw in text_lower for kw in keywords):
                tags.add(tag)

        return sorted(tags)

    def _extract_file_paths(self, text: str) -> list[str]:
        """Extract file paths from text."""
        return list(set(self.FILE_PATH_RE.findall(text)))

    @staticmethod
    def _make_id(content: str) -> str:
        """Generate a short ID from content."""
        h = hashlib.sha256(content.encode()).hexdigest()[:8]
        return f"ctx-{h}"


def format_reinjection(entries: list[ContextEntry]) -> str:
    """Format retrieved context entries for injection into Claude's context."""
    if not entries:
        return ""

    category_labels = {
        "decision": "Prior Decision",
        "constraint": "Constraint",
        "architecture": "Architecture Note",
        "file_note": "File Note",
        "error_fix": "Prior Fix",
    }

    lines = [
        "[CodeCradle Context Intelligence] Relevant context from prior conversations:",
    ]

    for entry in entries:
        label = category_labels.get(entry.category, entry.category.title())
        tag_str = f" [{', '.join(entry.tags)}]" if entry.tags else ""
        lines.append(f"  - [{label}]{tag_str} {entry.content}")

    return "\n".join(lines)
