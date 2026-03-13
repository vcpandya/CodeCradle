"""Pillar 7: Impact Radius — Compute blast radius before file changes.

Before Claude writes or edits a file, this pillar analyzes:
1. Which other files import/depend on the target file
2. Whether any dependents are on critical paths (auth, payments, etc.)
3. How many tests cover the target and its dependents

The result is injected as context via the PreToolUse hook so Claude
can make more informed decisions about how careful to be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from codecradle.pillars.p09_confidence import CRITICAL_PATH_PATTERNS


class ImpactLevel(str, Enum):
    MINIMAL = "minimal"    # 0 dependents
    LOW = "low"            # 1-2 dependents, no critical paths
    MODERATE = "moderate"  # 3-5 dependents or 1 critical path
    HIGH = "high"          # 6+ dependents or 2+ critical paths
    CRITICAL = "critical"  # Core module with many dependents + critical paths


@dataclass
class ImpactResult:
    """Result of an impact radius analysis."""

    target_file: str
    direct_dependents: list[str] = field(default_factory=list)
    transitive_dependents: list[str] = field(default_factory=list)
    critical_dependents: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    impact_level: ImpactLevel = ImpactLevel.MINIMAL
    exported_symbols: list[str] = field(default_factory=list)

    @property
    def total_affected(self) -> int:
        return len(set(self.direct_dependents + self.transitive_dependents))

    @property
    def has_critical_impact(self) -> bool:
        return len(self.critical_dependents) > 0

    @property
    def has_test_coverage(self) -> bool:
        return len(self.test_files) > 0


class ImpactAnalyzer:
    """Analyzes the impact radius of changing a file.

    Uses regex-based import scanning to build a dependency graph
    on the fly. Optionally enhances with Kuzu graph store if available.
    """

    # Import patterns by language for finding what a file imports
    IMPORT_PATTERNS = {
        ".py": [
            r"from\s+([\w.]+)\s+import",
            r"^import\s+([\w.]+)",
        ],
        ".js": [
            r"import\s+.*?from\s+['\"](.+?)['\"]",
            r"require\s*\(\s*['\"](.+?)['\"]\s*\)",
        ],
        ".ts": [
            r"import\s+.*?from\s+['\"](.+?)['\"]",
        ],
        ".tsx": [
            r"import\s+.*?from\s+['\"](.+?)['\"]",
        ],
        ".jsx": [
            r"import\s+.*?from\s+['\"](.+?)['\"]",
            r"require\s*\(\s*['\"](.+?)['\"]\s*\)",
        ],
        ".go": [
            r'"([\w/.-]+)"',
        ],
        ".java": [
            r"import\s+([\w.]+)",
        ],
        ".rs": [
            r"use\s+([\w:]+)",
        ],
    }

    # Function/class export patterns for identifying what a file provides
    EXPORT_PATTERNS = {
        ".py": [
            r"^(?:class|def|async\s+def)\s+(\w+)",
        ],
        ".js": [
            r"export\s+(?:default\s+)?(?:function|class|const|let|var)\s+(\w+)",
            r"module\.exports\s*=\s*(\w+)",
            r"^(?:function|class)\s+(\w+)",
        ],
        ".ts": [
            r"export\s+(?:default\s+)?(?:function|class|const|let|var|interface|type)\s+(\w+)",
            r"^(?:function|class)\s+(\w+)",
        ],
        ".tsx": [
            r"export\s+(?:default\s+)?(?:function|class|const|let|var|interface|type)\s+(\w+)",
            r"^(?:function|class)\s+(\w+)",
        ],
    }

    SUPPORTED_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs"}

    EXCLUDE_DIRS = {
        "node_modules", ".git", "__pycache__", ".venv", "venv",
        "dist", "build", ".tox", ".eggs", ".mypy_cache",
    }

    def __init__(self, project_root: Path, graph_store=None):
        self.project_root = project_root
        self.graph_store = graph_store

    def analyze(self, file_path: str, max_depth: int = 3) -> ImpactResult:
        """Analyze the impact radius of changing a file.

        Args:
            file_path: Relative path to the file being changed.
            max_depth: Max depth for transitive dependency search.

        Returns:
            ImpactResult with all affected files and risk assessment.
        """
        result = ImpactResult(target_file=file_path)

        # Try graph store first (faster, pre-indexed)
        if self.graph_store and self.graph_store.is_ready:
            result = self._analyze_via_graph(file_path, max_depth)
        else:
            result = self._analyze_via_scan(file_path, max_depth)

        # Extract exported symbols from the target
        result.exported_symbols = self._get_exported_symbols(file_path)

        # Classify dependents
        result.critical_dependents = self._find_critical(
            result.direct_dependents + result.transitive_dependents
        )
        result.test_files = self._find_tests(
            result.direct_dependents + result.transitive_dependents
        )

        # Compute impact level
        result.impact_level = self._compute_level(result)

        return result

    def _analyze_via_graph(self, file_path: str, max_depth: int) -> ImpactResult:
        """Use Kuzu graph store for fast impact analysis."""
        result = ImpactResult(target_file=file_path)

        try:
            rows = self.graph_store.get_impact_radius(file_path, depth=1)
            result.direct_dependents = [r[0] for r in rows if r]

            if max_depth > 1:
                rows = self.graph_store.get_impact_radius(file_path, depth=max_depth)
                all_deps = {r[0] for r in rows if r}
                result.transitive_dependents = [
                    f for f in all_deps if f not in result.direct_dependents
                ]
        except Exception:
            # Fall back to scan if graph query fails
            return self._analyze_via_scan(file_path, max_depth)

        return result

    def _analyze_via_scan(self, file_path: str, max_depth: int) -> ImpactResult:
        """Scan project files to find dependents of the target file."""
        result = ImpactResult(target_file=file_path)

        # Build a map: file → list of modules/files it imports
        target_names = self._get_importable_names(file_path)
        if not target_names:
            return result

        # Scan all project files for imports of the target
        direct = set()
        for src_file in self._iter_source_files():
            rel = str(src_file.relative_to(self.project_root)).replace("\\", "/")
            if rel == file_path:
                continue
            if self._file_imports_target(src_file, target_names):
                direct.add(rel)

        result.direct_dependents = sorted(direct)

        # Transitive dependents (BFS)
        if max_depth > 1 and direct:
            transitive = set()
            frontier = set(direct)
            visited = {file_path} | direct

            for _ in range(max_depth - 1):
                next_frontier = set()
                for dep_path in frontier:
                    dep_names = self._get_importable_names(dep_path)
                    if not dep_names:
                        continue
                    for src_file in self._iter_source_files():
                        rel = str(src_file.relative_to(self.project_root)).replace("\\", "/")
                        if rel in visited:
                            continue
                        if self._file_imports_target(src_file, dep_names):
                            next_frontier.add(rel)
                            transitive.add(rel)

                visited |= next_frontier
                frontier = next_frontier
                if not frontier:
                    break

            result.transitive_dependents = sorted(transitive)

        return result

    def _get_importable_names(self, file_path: str) -> set[str]:
        """Get the set of names that other files might use to import this file.

        For Python: 'src/utils/helpers.py' → {'utils.helpers', 'helpers', 'src.utils.helpers'}
        For JS/TS: 'src/utils/helpers.ts' → {'./utils/helpers', '../utils/helpers', 'utils/helpers'}
        """
        names = set()
        path = Path(file_path)

        # Base name without extension
        stem = path.stem
        names.add(stem)

        # For Python: dotted module path
        if path.suffix == ".py":
            # Build dotted paths from different starting points
            parts = list(path.with_suffix("").parts)
            for i in range(len(parts)):
                dotted = ".".join(parts[i:])
                names.add(dotted)
            # Also handle __init__.py (package imports)
            if stem == "__init__":
                parent_parts = list(path.parent.parts)
                for i in range(len(parent_parts)):
                    names.add(".".join(parent_parts[i:]))

        # For JS/TS: relative path patterns
        if path.suffix in (".js", ".ts", ".tsx", ".jsx"):
            # Without extension
            no_ext = str(path.with_suffix("")).replace("\\", "/")
            names.add(no_ext)
            # Various relative forms
            if "/" in no_ext:
                parts = no_ext.split("/")
                for i in range(len(parts)):
                    names.add("/".join(parts[i:]))

        return names

    def _file_imports_target(self, src_file: Path, target_names: set[str]) -> bool:
        """Check if a source file imports any of the target names."""
        ext = src_file.suffix
        patterns = self.IMPORT_PATTERNS.get(ext)
        if not patterns:
            return False

        try:
            content = src_file.read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeDecodeError):
            return False

        for pattern in patterns:
            for match in re.finditer(pattern, content, re.MULTILINE):
                import_target = match.group(1)
                # Check if the import references our target
                if import_target in target_names:
                    return True
                # Partial match: 'from utils.helpers import x' matches 'helpers'
                if any(name in import_target for name in target_names if len(name) > 2):
                    return True

        return False

    def _get_exported_symbols(self, file_path: str) -> list[str]:
        """Extract exported/public symbols from a file."""
        full_path = self.project_root / file_path
        if not full_path.exists():
            return []

        ext = full_path.suffix
        patterns = self.EXPORT_PATTERNS.get(ext)
        if not patterns:
            return []

        try:
            content = full_path.read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeDecodeError):
            return []

        symbols = []
        for pattern in patterns:
            for match in re.finditer(pattern, content, re.MULTILINE):
                name = match.group(1)
                if not name.startswith("_"):
                    symbols.append(name)

        return sorted(set(symbols))

    def _iter_source_files(self):
        """Iterate over all supported source files in the project."""
        for file_path in self.project_root.rglob("*"):
            if any(part in self.EXCLUDE_DIRS for part in file_path.parts):
                continue
            if file_path.suffix in self.SUPPORTED_EXTENSIONS and file_path.is_file():
                yield file_path

    def _find_critical(self, dependents: list[str]) -> list[str]:
        """Find dependents that are on critical paths."""
        critical = []
        for dep in dependents:
            dep_lower = dep.lower()
            if any(re.search(p, dep_lower) for p in CRITICAL_PATH_PATTERNS):
                critical.append(dep)
        return critical

    def _find_tests(self, dependents: list[str]) -> list[str]:
        """Find test files among dependents."""
        test_patterns = [r"test[s_/\\]", r"\.test\.", r"\.spec\.", r"__tests__"]
        tests = []
        for dep in dependents:
            if any(re.search(p, dep.lower()) for p in test_patterns):
                tests.append(dep)
        return tests

    def _compute_level(self, result: ImpactResult) -> ImpactLevel:
        """Compute the overall impact level."""
        total = result.total_affected
        critical_count = len(result.critical_dependents)

        if total == 0:
            return ImpactLevel.MINIMAL
        if critical_count >= 2 or (total >= 6 and critical_count >= 1):
            return ImpactLevel.CRITICAL
        if total >= 6 or critical_count >= 2:
            return ImpactLevel.HIGH
        if total >= 3 or critical_count >= 1:
            return ImpactLevel.MODERATE
        return ImpactLevel.LOW


def format_impact(result: ImpactResult) -> str:
    """Format impact analysis for injection into Claude's context."""
    if result.impact_level == ImpactLevel.MINIMAL:
        return ""

    level_icons = {
        "low": "LOW",
        "moderate": "MODERATE",
        "high": "HIGH",
        "critical": "CRITICAL",
    }

    lines = [
        f"[CodeCradle Impact Radius] {level_icons.get(result.impact_level.value, '?')} "
        f"— Changing '{result.target_file}' affects {result.total_affected} file(s)",
    ]

    if result.direct_dependents:
        lines.append(f"  Direct dependents ({len(result.direct_dependents)}):")
        for dep in result.direct_dependents[:10]:
            marker = " [CRITICAL]" if dep in result.critical_dependents else ""
            lines.append(f"    - {dep}{marker}")
        if len(result.direct_dependents) > 10:
            lines.append(f"    ... and {len(result.direct_dependents) - 10} more")

    if result.transitive_dependents:
        lines.append(f"  Transitive dependents ({len(result.transitive_dependents)}):")
        for dep in result.transitive_dependents[:5]:
            marker = " [CRITICAL]" if dep in result.critical_dependents else ""
            lines.append(f"    - {dep}{marker}")
        if len(result.transitive_dependents) > 5:
            lines.append(f"    ... and {len(result.transitive_dependents) - 5} more")

    if result.exported_symbols:
        lines.append(f"  Exported symbols: {', '.join(result.exported_symbols[:15])}")
        if len(result.exported_symbols) > 15:
            lines.append(f"    ... and {len(result.exported_symbols) - 15} more")

    if result.critical_dependents:
        lines.append(
            f"  WARNING: {len(result.critical_dependents)} critical path(s) affected — "
            "verify changes don't break auth, payments, or security."
        )

    if not result.has_test_coverage:
        lines.append("  NOTE: No test files found among dependents — consider adding tests.")

    return "\n".join(lines)
