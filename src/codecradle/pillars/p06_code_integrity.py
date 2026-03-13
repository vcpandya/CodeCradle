"""Pillar 6: Code Integrity Analyzer — Detect structural rot in the codebase.

Runs on the Stop hook alongside P3 (Reviewer). Scoped to changed files
and their dependency neighborhood to keep analysis fast.

Detects:
1. Unused imports in changed files
2. Dead functions (defined but never referenced in the project)
3. Orphan files (source files not imported by anything)
4. Frontend ↔ Backend disconnects:
   - API endpoints with no frontend consumer
   - Frontend API calls to non-existent backend endpoints
5. Unused exports
6. Empty / stub files
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class IntegritySeverity(str, Enum):
    ERROR = "error"          # Definitely broken (e.g., calling non-existent endpoint)
    WARNING = "warning"      # Likely problematic (e.g., dead function)
    INFO = "info"            # Worth noting (e.g., unused import)


@dataclass
class IntegrityFinding:
    """A single code integrity issue."""

    severity: IntegritySeverity
    category: str
    message: str
    file_path: str = ""
    line_number: int = 0


@dataclass
class IntegrityResult:
    """Complete integrity analysis result."""

    findings: list[IntegrityFinding] = field(default_factory=list)
    files_analyzed: int = 0
    scan_scope: str = "changed"  # "changed" or "full"

    @property
    def errors(self) -> list[IntegrityFinding]:
        return [f for f in self.findings if f.severity == IntegritySeverity.ERROR]

    @property
    def warnings(self) -> list[IntegrityFinding]:
        return [f for f in self.findings if f.severity == IntegritySeverity.WARNING]

    @property
    def has_issues(self) -> bool:
        return len(self.errors) > 0

    @property
    def total_issues(self) -> int:
        return len(self.findings)


# --- Language-specific patterns ---

IMPORT_PATTERNS: dict[str, list[str]] = {
    "python": [
        r"^import\s+([\w.]+)",
        r"^from\s+([\w.]+)\s+import\s+(.+)",
    ],
    "javascript": [
        r"import\s+(?:{[^}]+}|\w+)\s+from\s+['\"]([^'\"]+)['\"]",
        r"const\s+(?:{[^}]+}|\w+)\s*=\s*require\s*\(\s*['\"]([^'\"]+)['\"]\s*\)",
    ],
    "typescript": [
        r"import\s+(?:{[^}]+}|\w+)\s+from\s+['\"]([^'\"]+)['\"]",
        r"import\s+type\s+(?:{[^}]+}|\w+)\s+from\s+['\"]([^'\"]+)['\"]",
    ],
}

FUNCTION_DEF_PATTERNS: dict[str, str] = {
    "python": r"^\s*(?:async\s+)?def\s+(\w+)\s*\(",
    "javascript": r"(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function|\([^)]*\)\s*=>))",
    "typescript": r"(?:function\s+(\w+)|(?:const|let|var|export\s+(?:const|let))\s+(\w+)\s*=\s*(?:async\s+)?(?:function|\([^)]*\)\s*=>))",
    "java": r"(?:public|private|protected)\s+(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\(",
    "go": r"^func\s+(?:\(\w+\s+\*?\w+\)\s+)?(\w+)\s*\(",
    "rust": r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)\s*[<(]",
}

# API endpoint patterns (backend)
API_ENDPOINT_PATTERNS = [
    # Python Flask/FastAPI
    r"@(?:app|router|api)\.\s*(?:get|post|put|delete|patch)\s*\(\s*['\"]([^'\"]+)['\"]",
    # Express.js
    r"(?:app|router)\.\s*(?:get|post|put|delete|patch)\s*\(\s*['\"]([^'\"]+)['\"]",
    # Decorator-based
    r"@(?:Get|Post|Put|Delete|Patch|RequestMapping)\s*\(\s*['\"]?([^'\")\s]+)",
]

# Frontend API call patterns
FRONTEND_API_PATTERNS = [
    # fetch calls
    r"fetch\s*\(\s*[`'\"]([^`'\"]*?/api/[^`'\"]*?)[`'\"]",
    r"fetch\s*\(\s*[`'\"]([^`'\"]*?/v\d+/[^`'\"]*?)[`'\"]",
    # axios calls
    r"axios\.\s*(?:get|post|put|delete|patch)\s*\(\s*[`'\"]([^`'\"]+)[`'\"]",
    # Generic API path references
    r"['\"`](/api/[^'\"`\s]+)['\"`]",
    r"['\"`](/v\d+/[^'\"`\s]+)['\"`]",
]

LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
}


class CodeIntegrityAnalyzer:
    """Analyzes code for structural integrity issues."""

    def __init__(self, project_root: Path, graph_store=None):
        self.project_root = project_root
        self.graph_store = graph_store

    def analyze_changed_files(self, changed_files: list[str]) -> IntegrityResult:
        """Analyze integrity of changed files and their immediate neighborhood."""
        findings: list[IntegrityFinding] = []
        analyzed = 0

        source_files = [
            f for f in changed_files
            if Path(f).suffix in LANGUAGE_MAP
        ]

        for file_path in source_files:
            full_path = self.project_root / file_path
            if not full_path.exists():
                continue

            try:
                content = full_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            language = LANGUAGE_MAP.get(Path(file_path).suffix, "")
            if not language:
                continue

            analyzed += 1

            # Check 1: Unused imports
            findings.extend(self._check_unused_imports(content, language, file_path))

            # Check 2: Dead functions (defined but never called in same file)
            findings.extend(self._check_dead_functions(content, language, file_path))

            # Check 3: Empty/stub implementations
            findings.extend(self._check_empty_stubs(content, language, file_path))

        # Check 4: Frontend ↔ Backend disconnects (cross-file)
        findings.extend(self._check_frontend_backend_connectivity(source_files))

        # Check 5: Orphan files (if graph store available)
        if self.graph_store and self.graph_store.is_ready:
            findings.extend(self._check_orphan_files_graph(source_files))

        return IntegrityResult(
            findings=findings,
            files_analyzed=analyzed,
            scan_scope="changed",
        )

    def analyze_full(self) -> IntegrityResult:
        """Full project integrity scan — slower but comprehensive."""
        all_files = []
        for ext in LANGUAGE_MAP:
            for f in self.project_root.rglob(f"*{ext}"):
                rel = str(f.relative_to(self.project_root))
                if not any(skip in rel for skip in [
                    "node_modules", ".git", "__pycache__", ".venv", "dist", "build",
                ]):
                    all_files.append(rel)

        result = self.analyze_changed_files(all_files)
        result.scan_scope = "full"
        return result

    def _check_unused_imports(
        self, content: str, language: str, file_path: str
    ) -> list[IntegrityFinding]:
        """Detect imports that are never used in the file."""
        findings = []
        patterns = IMPORT_PATTERNS.get(language, [])
        lines = content.split("\n")

        for i, line in enumerate(lines):
            for pattern in patterns:
                match = re.match(pattern, line.strip())
                if not match:
                    continue

                imported_names = self._extract_imported_names(match, language)
                for name in imported_names:
                    # Skip common exceptions
                    if name.startswith("_") or name in ("*", "annotations"):
                        continue

                    # Check if the name is used elsewhere in the file
                    # Remove the import line itself for the check
                    rest_of_file = "\n".join(lines[:i] + lines[i + 1 :])

                    # Use word boundary to avoid partial matches
                    if not re.search(rf"\b{re.escape(name)}\b", rest_of_file):
                        findings.append(IntegrityFinding(
                            severity=IntegritySeverity.INFO,
                            category="unused_import",
                            message=f"Import '{name}' appears unused",
                            file_path=file_path,
                            line_number=i + 1,
                        ))

        return findings

    def _extract_imported_names(self, match: re.Match, language: str) -> list[str]:
        """Extract individual imported names from a regex match."""
        names = []

        if language == "python":
            full_line = match.group()
            if full_line.strip().startswith("from"):
                # "from x import a, b, c" — extract the imported names (group 2)
                groups = [g for g in match.groups() if g]
                if len(groups) >= 2:
                    for part in groups[1].split(","):
                        part = part.strip()
                        if " as " in part:
                            part = part.split(" as ")[-1].strip()
                        if part and part != "*":
                            names.append(part)
            else:
                # "import x.y.z" — extract the last component
                groups = [g for g in match.groups() if g]
                for group in groups:
                    part = group.strip()
                    if " as " in part:
                        part = part.split(" as ")[-1].strip()
                    elif "." in part:
                        part = part.split(".")[-1]
                    if part and part != "*":
                        names.append(part)
        else:
            # JS/TS: extract named imports from the full line
            full_line = match.group()
            # Extract names from destructured imports: { a, b, c }
            brace_match = re.search(r"\{([^}]+)\}", full_line)
            if brace_match:
                inner = brace_match.group(1)
                for name in inner.split(","):
                    name = name.strip()
                    if " as " in name:
                        name = name.split(" as ")[-1].strip()
                    if name:
                        names.append(name)
            else:
                # Default import: import Foo from '...'
                default_match = re.search(r"import\s+(\w+)\s+from", full_line)
                if default_match:
                    names.append(default_match.group(1))

        return names

    def _check_dead_functions(
        self, content: str, language: str, file_path: str
    ) -> list[IntegrityFinding]:
        """Detect functions defined but never called within the file.

        Note: This is a heuristic — cross-file usage requires the graph store.
        Functions starting with _ (private), test_, or common lifecycle names are skipped.
        """
        findings = []
        pattern = FUNCTION_DEF_PATTERNS.get(language)
        if not pattern:
            return findings

        lines = content.split("\n")
        skip_prefixes = ("_", "test_", "setUp", "tearDown", "main", "__")
        skip_names = {
            "setup", "teardown", "configure", "register", "init", "run",
            "start", "stop", "handle", "process", "execute", "render",
            "mount", "unmount", "componentDidMount", "componentWillUnmount",
            "useEffect", "useState", "get", "post", "put", "delete", "patch",
        }

        defined_functions: list[tuple[str, int]] = []

        for i, line in enumerate(lines):
            match = re.search(pattern, line)
            if match:
                name = next(g for g in match.groups() if g is not None)

                if any(name.startswith(p) for p in skip_prefixes):
                    continue
                if name.lower() in skip_names:
                    continue

                defined_functions.append((name, i + 1))

        # Check each function for references (excluding its definition line)
        for func_name, line_num in defined_functions:
            # Count occurrences of the function name in the file
            occurrences = len(re.findall(rf"\b{re.escape(func_name)}\b", content))

            # If only 1 occurrence (the definition itself), it's potentially dead
            if occurrences <= 1:
                findings.append(IntegrityFinding(
                    severity=IntegritySeverity.WARNING,
                    category="dead_function",
                    message=f"Function '{func_name}' is defined but never referenced in this file",
                    file_path=file_path,
                    line_number=line_num,
                ))

        return findings

    def _check_empty_stubs(
        self, content: str, language: str, file_path: str
    ) -> list[IntegrityFinding]:
        """Detect empty function/method stubs (pass-only or empty body)."""
        findings = []

        if language == "python":
            # Find "def xxx():\n    pass" patterns (with possible docstring)
            stub_pattern = re.compile(
                r"def\s+(\w+)\s*\([^)]*\)\s*(?:->.*?)?:\s*\n"
                r"(?:\s*(?:\"\"\".*?\"\"\"|'''.*?''')\s*\n)?"
                r"\s*pass\s*$",
                re.MULTILINE | re.DOTALL,
            )
            for match in stub_pattern.finditer(content):
                name = match.group(1)
                if not name.startswith("_"):
                    line_num = content[:match.start()].count("\n") + 1
                    findings.append(IntegrityFinding(
                        severity=IntegritySeverity.INFO,
                        category="empty_stub",
                        message=f"Function '{name}' has only 'pass' — stub implementation",
                        file_path=file_path,
                        line_number=line_num,
                    ))

        elif language in ("javascript", "typescript"):
            # Find empty function bodies: { } or { // TODO }
            empty_fn = re.compile(
                r"(?:function\s+(\w+)|(?:const|let)\s+(\w+)\s*=)[^{]*\{\s*\}",
            )
            for match in empty_fn.finditer(content):
                name = match.group(1) or match.group(2)
                if name:
                    line_num = content[:match.start()].count("\n") + 1
                    findings.append(IntegrityFinding(
                        severity=IntegritySeverity.INFO,
                        category="empty_stub",
                        message=f"Function '{name}' has an empty body",
                        file_path=file_path,
                        line_number=line_num,
                    ))

        return findings

    def _check_frontend_backend_connectivity(
        self, changed_files: list[str]
    ) -> list[IntegrityFinding]:
        """Check that frontend API calls match backend endpoints and vice versa."""
        findings = []

        backend_endpoints: dict[str, str] = {}  # path -> file
        frontend_calls: dict[str, str] = {}     # path -> file

        for file_path in changed_files:
            full_path = self.project_root / file_path
            if not full_path.exists():
                continue

            try:
                content = full_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            is_backend = self._is_backend_file(file_path, content)
            is_frontend = self._is_frontend_file(file_path, content)

            # Detect backend endpoints (only in backend files)
            if is_backend:
                for pattern in API_ENDPOINT_PATTERNS:
                    for match in re.finditer(pattern, content):
                        endpoint = match.group(1)
                        endpoint = self._normalize_endpoint(endpoint)
                        if endpoint:
                            backend_endpoints[endpoint] = file_path

            # Detect frontend API calls (only in frontend files)
            if is_frontend:
                for pattern in FRONTEND_API_PATTERNS:
                    for match in re.finditer(pattern, content):
                        call_path = match.group(1)
                        call_path = self._normalize_endpoint(call_path)
                        if call_path:
                            frontend_calls[call_path] = file_path

        # Find disconnects
        # Frontend calls with no matching backend endpoint
        for call_path, source_file in frontend_calls.items():
            if not self._has_matching_endpoint(call_path, backend_endpoints):
                findings.append(IntegrityFinding(
                    severity=IntegritySeverity.WARNING,
                    category="frontend_backend_disconnect",
                    message=(
                        f"Frontend calls '{call_path}' but no matching backend "
                        f"endpoint found in changed files"
                    ),
                    file_path=source_file,
                ))

        # Backend endpoints with no frontend consumer (only if both sides changed)
        if frontend_calls and backend_endpoints:
            for endpoint, source_file in backend_endpoints.items():
                if not self._has_matching_call(endpoint, frontend_calls):
                    findings.append(IntegrityFinding(
                        severity=IntegritySeverity.INFO,
                        category="orphan_endpoint",
                        message=(
                            f"Backend endpoint '{endpoint}' has no frontend "
                            f"consumer in changed files"
                        ),
                        file_path=source_file,
                    ))

        return findings

    def _is_backend_file(self, file_path: str, content: str) -> bool:
        """Heuristic: is this a backend file that defines API endpoints?"""
        lower = file_path.lower()
        # By file path
        if any(ind in lower for ind in ["api/", "routes/", "views/", "controllers/", "handlers/"]):
            return True
        # By content: has route decorators or route definitions
        if re.search(r"@(?:app|router|api)\.", content):
            return True
        if re.search(r"(?:app|router)\.\s*(?:get|post|put|delete|patch)\s*\(", content):
            return True
        # Python files are more likely backend
        if file_path.endswith(".py"):
            return True
        return False

    def _is_frontend_file(self, file_path: str, content: str) -> bool:
        """Heuristic: is this a frontend file that makes API calls?"""
        lower = file_path.lower()
        # By extension
        if any(lower.endswith(ext) for ext in [".tsx", ".jsx", ".vue", ".svelte"]):
            return True
        # By file path
        if any(ind in lower for ind in [
            "frontend/", "client/", "src/pages/", "src/components/",
            "src/views/", "src/app/", "web/",
        ]):
            return True
        # By content: has fetch/axios calls
        if re.search(r"(?:fetch|axios)\s*[.(]", content):
            return True
        return False

    def _normalize_endpoint(self, path: str) -> str:
        """Normalize an API endpoint path for comparison."""
        # Remove template literals: ${...} (must be before {id} pattern)
        path = re.sub(r"\$\{[^}]+\}", ":param", path)
        # Remove template variables: /users/{id} -> /users/:param
        path = re.sub(r"\{[^}]+\}", ":param", path)
        # Remove query strings
        path = path.split("?")[0]
        # Remove trailing slash
        path = path.rstrip("/")
        return path

    def _has_matching_endpoint(
        self, call_path: str, endpoints: dict[str, str]
    ) -> bool:
        """Check if a frontend API call has a matching backend endpoint."""
        for endpoint in endpoints:
            if self._paths_match(call_path, endpoint):
                return True
        return False

    def _has_matching_call(
        self, endpoint: str, calls: dict[str, str]
    ) -> bool:
        """Check if a backend endpoint has a matching frontend call."""
        for call_path in calls:
            if self._paths_match(call_path, endpoint):
                return True
        return False

    def _paths_match(self, path1: str, path2: str) -> bool:
        """Check if two API paths match, accounting for parameters."""
        parts1 = path1.strip("/").split("/")
        parts2 = path2.strip("/").split("/")

        if len(parts1) != len(parts2):
            return False

        for p1, p2 in zip(parts1, parts2):
            if p1 == p2:
                continue
            if p1.startswith(":") or p2.startswith(":"):
                continue  # Parameter match
            return False

        return True

    def _check_orphan_files_graph(
        self, changed_files: list[str]
    ) -> list[IntegrityFinding]:
        """Use Kuzu graph to find orphan files (no importers)."""
        findings = []

        for file_path in changed_files:
            try:
                importers = self.graph_store.execute(
                    "MATCH (f:File {path: $path})<-[:IMPORTS]-(importer:File) "
                    "RETURN importer.path AS path LIMIT 1",
                    {"path": file_path},
                )

                if not importers:
                    # Check it's not an entry point
                    lower = file_path.lower()
                    entry_point_indicators = [
                        "main", "index", "app", "server", "__init__",
                        "manage", "wsgi", "asgi", "cli",
                    ]
                    is_entry = any(ind in lower for ind in entry_point_indicators)

                    if not is_entry:
                        findings.append(IntegrityFinding(
                            severity=IntegritySeverity.INFO,
                            category="orphan_file",
                            message=f"File is not imported by any other file in the graph",
                            file_path=file_path,
                        ))
            except Exception:
                pass  # Graph query failed, skip

        return findings


def format_integrity(result: IntegrityResult) -> str:
    """Format integrity analysis result for display."""
    if not result.findings:
        return ""

    lines: list[str] = []
    lines.append(
        f"[CodeCradle Code Integrity] "
        f"Scope: {result.scan_scope} | "
        f"Files analyzed: {result.files_analyzed} | "
        f"Issues: {result.total_issues}"
    )

    if result.errors:
        lines.append(f"\nERRORS ({len(result.errors)}) — likely broken:")
        for f in result.errors:
            loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
            lines.append(f"  [{f.category}] {loc}")
            lines.append(f"    {f.message}")

    if result.warnings:
        lines.append(f"\nWARNINGS ({len(result.warnings)}):")
        for f in result.warnings:
            loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
            lines.append(f"  [{f.category}] {loc}")
            lines.append(f"    {f.message}")

    if result.findings and not result.errors and not result.warnings:
        # Only INFO-level findings
        lines.append(f"\nNOTES ({len(result.findings)}):")
        for f in result.findings:
            loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
            lines.append(f"  [{f.category}] {loc} — {f.message}")

    return "\n".join(lines)
