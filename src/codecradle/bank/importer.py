"""Import best practices from external sources — URLs, markdown files, manual input."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from .models import Practice, PracticeCategory, PracticeSourceType
from .store import PracticeStore


class PracticeImporter:
    """Imports best practices from various external sources into the bank."""

    def __init__(self, store: PracticeStore):
        self.store = store

    def from_json_file(self, file_path: Path) -> list[Practice]:
        """Import practices from a structured JSON file."""
        data = json.loads(file_path.read_text())
        practices = []

        items = data if isinstance(data, list) else [data]
        for item in items:
            item.setdefault("source_type", PracticeSourceType.CURATED.value)
            item.setdefault("source_description", f"Imported from {file_path.name}")
            practice = Practice.model_validate(item)
            self.store.save(practice)
            practices.append(practice)

        return practices

    def from_markdown_file(self, file_path: Path) -> list[Practice]:
        """Parse a markdown file containing best practices.

        Expected format — each practice as a section:
        ## [Category] Practice Title
        **Practice:** What to do
        **Why:** Reasoning
        **Example:** Code or description
        **Tags:** tag1, tag2
        """
        content = file_path.read_text()
        practices = []

        sections = content.split("\n## ")
        for section in sections[1:]:  # Skip content before first ##
            practice = self._parse_markdown_section(section, file_path.name)
            if practice:
                self.store.save(practice)
                practices.append(practice)

        return practices

    def _parse_markdown_section(self, section: str, source_name: str) -> Practice | None:
        """Parse a single markdown section into a Practice."""
        lines = section.strip().split("\n")
        if not lines:
            return None

        # Parse title line: "[Category] Title"
        title_line = lines[0].strip()
        category = PracticeCategory.CODE_STRUCTURE  # default
        title = title_line

        if title_line.startswith("[") and "]" in title_line:
            cat_str = title_line[1 : title_line.index("]")].lower().replace(" ", "_")
            title = title_line[title_line.index("]") + 1 :].strip()
            try:
                category = PracticeCategory(cat_str)
            except ValueError:
                pass

        # Parse fields
        fields: dict[str, str] = {}
        current_field = ""
        for line in lines[1:]:
            stripped = line.strip()
            if stripped.startswith("**") and ":**" in stripped:
                key = stripped.split(":**")[0].replace("**", "").lower()
                value = stripped.split(":**", 1)[1].strip()
                fields[key] = value
                current_field = key
            elif current_field and stripped:
                fields[current_field] += "\n" + stripped

        tags = [t.strip() for t in fields.get("tags", "").split(",") if t.strip()]
        triggers = [t.strip() for t in fields.get("triggers", "").split(",") if t.strip()]

        return Practice(
            category=category,
            title=title,
            practice=fields.get("practice", ""),
            why=fields.get("why", ""),
            example=fields.get("example", ""),
            anti_pattern=fields.get("anti-pattern", fields.get("anti_pattern", "")),
            tags=tags,
            context_triggers=triggers,
            source_type=PracticeSourceType.CURATED,
            source_description=f"Imported from {source_name}",
        )

    async def from_url(self, url: str) -> list[Practice]:
        """Fetch content from a URL and extract practices.

        Returns raw content for LLM-based extraction (P2 Context Injector
        will handle the LLM call to structure the content into practices).
        """
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
            response = await client.get(url)
            response.raise_for_status()

        # Store raw content for LLM extraction
        # The actual extraction is delegated to the generator module
        # which uses Claude to structure the content into Practice objects
        raw_practice = Practice(
            category=PracticeCategory.CODE_STRUCTURE,
            title=f"Imported from {url}",
            practice=response.text[:5000],  # Truncate for initial storage
            why="Pending LLM extraction — raw import",
            source_type=PracticeSourceType.CURATED,
            source_url=url,
            source_description=f"Raw import from {url}",
            tags=["pending_extraction"],
        )

        self.store.save(raw_practice)
        return [raw_practice]

    def from_manual(
        self,
        title: str,
        practice: str,
        why: str,
        category: PracticeCategory,
        *,
        example: str = "",
        tags: list[str] | None = None,
        triggers: list[str] | None = None,
    ) -> Practice:
        """Add a practice manually."""
        p = Practice(
            category=category,
            title=title,
            practice=practice,
            why=why,
            example=example,
            tags=tags or [],
            context_triggers=triggers or [],
            source_type=PracticeSourceType.CURATED,
            source_description="Manually added",
        )
        self.store.save(p)
        return p
