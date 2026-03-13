"""Pillar 11: Reusable Implementation Library — Discover, store, and adapt past implementations.

Captures reusable code patterns across projects so they can be discovered
and adapted when building similar features. Examples:
- HeyGen LiveAvatar integration
- Email OTP flow
- Stripe payment setup
- OAuth2 social login

Each implementation entry contains:
- What it does (title, description, tags)
- The actual code (multi-file snippets)
- Setup/integration notes
- Dependencies required
- Which projects use it

Retrieval is keyword + tag-based (local), with optional vector search via LEANN.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class CodeSnippet:
    """A single file/code snippet within an implementation."""

    file_path: str  # Relative path like "src/auth/otp.py"
    language: str
    code: str
    description: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CodeSnippet":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Implementation:
    """A reusable implementation pattern."""

    id: str
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    category: str = ""  # "auth", "payment", "integration", "ui", "data", etc.
    snippets: list[CodeSnippet] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    setup_notes: str = ""
    projects_using: list[str] = field(default_factory=list)
    source_project: str = ""
    timestamp: str = ""
    usage_count: int = 0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["snippets"] = [s.to_dict() for s in self.snippets]
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "Implementation":
        snippets_data = data.pop("snippets", [])
        filtered = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        impl = cls(**filtered)
        impl.snippets = [CodeSnippet.from_dict(s) for s in snippets_data]
        return impl


class ImplementationStore:
    """Manages reusable implementations in local storage."""

    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.storage_file = storage_dir / "implementations.json"

    def _load(self) -> list[Implementation]:
        if not self.storage_file.exists():
            return []
        try:
            data = json.loads(self.storage_file.read_text(encoding="utf-8"))
            return [Implementation.from_dict(i) for i in data]
        except (json.JSONDecodeError, KeyError):
            return []

    def _save(self, entries: list[Implementation]) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.storage_file.write_text(
            json.dumps([e.to_dict() for e in entries], indent=2),
            encoding="utf-8",
        )

    def save(self, impl: Implementation) -> None:
        """Save an implementation, updating if ID already exists."""
        entries = self._load()
        for i, existing in enumerate(entries):
            if existing.id == impl.id:
                entries[i] = impl
                self._save(entries)
                return
        entries.append(impl)
        self._save(entries)

    def get(self, impl_id: str) -> Implementation | None:
        for entry in self._load():
            if entry.id == impl_id:
                return entry
        return None

    def delete(self, impl_id: str) -> bool:
        entries = self._load()
        for i, entry in enumerate(entries):
            if entry.id == impl_id:
                entries.pop(i)
                self._save(entries)
                return True
        return False

    def list_all(
        self,
        category: str | None = None,
        limit: int = 50,
    ) -> list[Implementation]:
        """List implementations, optionally filtered by category."""
        entries = self._load()
        if category:
            entries = [e for e in entries if e.category == category]
        # Sort by usage count descending
        entries.sort(key=lambda e: e.usage_count, reverse=True)
        return entries[:limit]

    def search(
        self,
        query: str,
        max_results: int = 5,
        category: str | None = None,
    ) -> list[Implementation]:
        """Search implementations by keyword matching.

        Matches against title, description, tags, category, and snippet descriptions.
        """
        entries = self._load()
        if category:
            entries = [e for e in entries if e.category == category]

        query_words = set(query.lower().split())
        scored: list[tuple[float, Implementation]] = []

        for entry in entries:
            score = self._relevance_score(entry, query_words)
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [impl for _, impl in scored[:max_results]]

    def increment_usage(self, impl_id: str) -> bool:
        """Increment usage count when an implementation is reused."""
        entries = self._load()
        for entry in entries:
            if entry.id == impl_id:
                entry.usage_count += 1
                self._save(entries)
                return True
        return False

    def _relevance_score(self, impl: Implementation, query_words: set[str]) -> float:
        """Compute relevance of an implementation to query words."""
        score = 0.0

        # Title match (high weight)
        title_words = set(impl.title.lower().split())
        title_overlap = query_words & title_words
        score += len(title_overlap) * 3.0

        # Tag match (high weight)
        tag_words = {t.lower() for t in impl.tags}
        tag_overlap = query_words & tag_words
        score += len(tag_overlap) * 2.5

        # Category match
        if impl.category.lower() in query_words:
            score += 2.0

        # Description match
        desc_words = set(impl.description.lower().split())
        desc_overlap = query_words & desc_words
        score += len(desc_overlap) * 1.0

        # Snippet descriptions
        for snippet in impl.snippets:
            snippet_words = set(snippet.description.lower().split())
            snippet_overlap = query_words & snippet_words
            score += len(snippet_overlap) * 0.5

        # Dependency match
        dep_words = {d.lower() for d in impl.dependencies}
        dep_overlap = query_words & dep_words
        score += len(dep_overlap) * 1.5

        return score


class ImplementationExtractor:
    """Extracts reusable implementation patterns from project source code."""

    # Patterns that indicate a reusable feature boundary
    FEATURE_MARKERS = [
        r"(?:class|def|function|const)\s+(\w*(?:Auth|Login|OAuth|SSO)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Payment|Stripe|Checkout|Billing)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Email|OTP|Verification|SMS)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Upload|Storage|S3|Bucket)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:WebSocket|Socket|LiveAvatar|Stream)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Search|Elastic|Algolia|Index)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Cache|Redis|Memcache)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Queue|Worker|Job|Celery|Bull)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Notification|Push|Alert)\w*)",
        r"(?:class|def|function|const)\s+(\w*(?:Analytics|Tracking|Metric)\w*)",
    ]

    # Category detection from file paths and content
    CATEGORY_PATTERNS = {
        "auth": [r"auth", r"login", r"oauth", r"sso", r"session", r"jwt"],
        "payment": [r"payment", r"stripe", r"checkout", r"billing", r"charge"],
        "email": [r"email", r"smtp", r"otp", r"verification", r"mailer"],
        "storage": [r"upload", r"s3", r"storage", r"bucket", r"file"],
        "realtime": [r"websocket", r"socket", r"stream", r"live", r"realtime"],
        "search": [r"search", r"elastic", r"algolia", r"index", r"query"],
        "cache": [r"cache", r"redis", r"memcache"],
        "queue": [r"queue", r"worker", r"job", r"celery", r"bull"],
        "notification": [r"notification", r"push", r"alert", r"sms"],
        "integration": [r"api", r"client", r"sdk", r"webhook", r"integration"],
    }

    SUPPORTED_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".rs"}
    EXCLUDE_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "dist", "build"}

    def __init__(self, project_root: Path, project_name: str = ""):
        self.project_root = project_root
        self.project_name = project_name or project_root.name

    def scan(self) -> list[Implementation]:
        """Scan the project for reusable implementation patterns."""
        implementations: list[Implementation] = []
        feature_files: dict[str, list[Path]] = {}  # category → files

        for file_path in self._iter_source_files():
            try:
                content = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            category = self._detect_category(file_path, content)
            if category:
                feature_files.setdefault(category, []).append(file_path)

        # Group related files into implementations
        for category, files in feature_files.items():
            impl = self._build_implementation(category, files)
            if impl:
                implementations.append(impl)

        return implementations

    def extract_from_files(
        self,
        file_paths: list[str],
        title: str,
        description: str = "",
        category: str = "",
        tags: list[str] | None = None,
    ) -> Implementation | None:
        """Manually extract an implementation from specific files."""
        snippets = []
        deps = set()

        for fp in file_paths:
            full_path = self.project_root / fp
            if not full_path.exists():
                continue

            try:
                content = full_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            language = self._detect_language(full_path)
            snippets.append(CodeSnippet(
                file_path=fp,
                language=language,
                code=content,
                description=f"Implementation in {fp}",
            ))

            # Extract dependencies
            deps.update(self._extract_deps(content, language))

        if not snippets:
            return None

        impl_id = f"impl-{hashlib.sha256(title.encode()).hexdigest()[:8]}"

        return Implementation(
            id=impl_id,
            title=title,
            description=description or f"Implementation: {title}",
            tags=tags or [],
            category=category or self._detect_category_from_title(title),
            snippets=snippets,
            dependencies=sorted(deps),
            source_project=self.project_name,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    def _iter_source_files(self):
        for file_path in self.project_root.rglob("*"):
            if any(part in self.EXCLUDE_DIRS for part in file_path.parts):
                continue
            if file_path.suffix in self.SUPPORTED_EXTENSIONS and file_path.is_file():
                yield file_path

    def _detect_category(self, file_path: Path, content: str) -> str:
        """Detect the feature category of a file."""
        text = f"{file_path.name} {content[:500]}".lower()
        for category, patterns in self.CATEGORY_PATTERNS.items():
            if any(re.search(p, text) for p in patterns):
                return category
        return ""

    def _detect_category_from_title(self, title: str) -> str:
        title_lower = title.lower()
        for category, patterns in self.CATEGORY_PATTERNS.items():
            if any(re.search(p, title_lower) for p in patterns):
                return category
        return "general"

    def _detect_language(self, file_path: Path) -> str:
        lang_map = {
            ".py": "python", ".js": "javascript", ".ts": "typescript",
            ".tsx": "typescript", ".jsx": "javascript", ".go": "go",
            ".java": "java", ".rs": "rust",
        }
        return lang_map.get(file_path.suffix, "text")

    def _build_implementation(
        self, category: str, files: list[Path]
    ) -> Implementation | None:
        """Build an implementation from a group of related files."""
        snippets = []
        deps = set()

        for file_path in files[:10]:  # Limit files per implementation
            try:
                content = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            rel_path = str(file_path.relative_to(self.project_root)).replace("\\", "/")
            language = self._detect_language(file_path)

            snippets.append(CodeSnippet(
                file_path=rel_path,
                language=language,
                code=content,
                description=f"{category} implementation in {rel_path}",
            ))
            deps.update(self._extract_deps(content, language))

        if not snippets:
            return None

        title = f"{category.title()} Implementation"
        impl_id = f"impl-{category}-{self.project_name}"

        return Implementation(
            id=impl_id,
            title=title,
            description=f"Auto-discovered {category} implementation from {self.project_name}",
            tags=[category, self.project_name, "auto-discovered"],
            category=category,
            snippets=snippets,
            dependencies=sorted(deps),
            source_project=self.project_name,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    def _extract_deps(self, content: str, language: str) -> set[str]:
        """Extract external dependency names from code."""
        deps = set()

        if language == "python":
            for match in re.finditer(r"^(?:from|import)\s+([\w]+)", content, re.MULTILINE):
                pkg = match.group(1)
                # Skip stdlib
                if pkg not in ("os", "sys", "re", "json", "pathlib", "typing",
                               "datetime", "collections", "functools", "hashlib",
                               "dataclasses", "enum", "abc", "io", "math",
                               "unittest", "logging", "subprocess", "shutil",
                               "tempfile", "uuid", "copy", "itertools"):
                    deps.add(pkg)

        elif language in ("javascript", "typescript"):
            for match in re.finditer(r"(?:import\s+.*?\s+from\s+|import\s+|require\s*\()['\"]([^./][^'\"]*)['\"]", content):
                pkg = match.group(1).split("/")[0]
                if not pkg.startswith("@"):
                    deps.add(pkg)
                else:
                    # Scoped packages like @stripe/stripe-js
                    scoped_match = re.match(r"(@[^/]+/[^/]+)", match.group(1))
                    if scoped_match:
                        deps.add(scoped_match.group(1))

        return deps


def format_implementation(impl: Implementation) -> str:
    """Format a single implementation for display."""
    lines = [
        f"  [{impl.id}] {impl.title}",
        f"    Category: {impl.category} | Tags: {', '.join(impl.tags[:5])}",
        f"    Files: {len(impl.snippets)} | Uses: {impl.usage_count}",
    ]
    if impl.description:
        lines.append(f"    {impl.description[:100]}")
    if impl.dependencies:
        lines.append(f"    Deps: {', '.join(impl.dependencies[:8])}")
    return "\n".join(lines)


def format_implementation_list(impls: list[Implementation]) -> str:
    """Format a list of implementations for display."""
    if not impls:
        return "No implementations found."
    lines = ["Reusable Implementations:"]
    for impl in impls:
        lines.append(format_implementation(impl))
    return "\n".join(lines)


def format_implementation_for_injection(impls: list[Implementation]) -> str:
    """Format implementations for context injection (concise, code-focused)."""
    if not impls:
        return ""

    lines = [
        "[CodeCradle Implementation Library] Relevant reusable implementations found:",
    ]

    for impl in impls[:3]:  # Limit to 3 for context window
        lines.append(f"\n  ** {impl.title} ** (from {impl.source_project or 'library'})")
        if impl.description:
            lines.append(f"  {impl.description[:150]}")
        if impl.dependencies:
            lines.append(f"  Dependencies: {', '.join(impl.dependencies[:5])}")
        if impl.setup_notes:
            lines.append(f"  Setup: {impl.setup_notes[:150]}")

        # Show key snippets (abbreviated)
        for snippet in impl.snippets[:2]:
            lines.append(f"  File: {snippet.file_path} ({snippet.language})")
            # Show first 15 lines of code
            code_lines = snippet.code.strip().split("\n")[:15]
            for cl in code_lines:
                lines.append(f"    {cl}")
            if len(snippet.code.strip().split("\n")) > 15:
                lines.append(f"    ... ({len(snippet.code.strip().split(chr(10)))} lines total)")

    return "\n".join(lines)
