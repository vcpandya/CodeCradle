"""Pillar 12: Dependency Health Monitor — Check dependencies after manifest changes.

When a dependency manifest file (package.json, requirements.txt, pyproject.toml, etc.)
is modified, this pillar analyzes:

1. Version pinning: Are dependencies pinned or using loose ranges?
2. Known vulnerability patterns: Common packages with known issues
3. License concerns: Copyleft or problematic licenses (when detectable)
4. Abandoned packages: Deprecated or unmaintained packages
5. Duplicate/conflicting versions

Analysis is local and fast — no network calls required. For deeper checks,
users can run `codecradle deps audit` which uses `pip-audit`, `npm audit`, etc.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class DepIssueSeverity(str, Enum):
    ERROR = "error"        # Known vulnerability, must fix
    WARNING = "warning"    # Loose pinning, deprecated package
    INFO = "info"          # Suggestions for improvement


class DepIssueCategory(str, Enum):
    VULNERABILITY = "vulnerability"
    ABANDONED = "abandoned"
    PINNING = "pinning"
    LICENSE = "license"
    DUPLICATE = "duplicate"


@dataclass
class DepIssue:
    """A single dependency health issue."""

    severity: DepIssueSeverity
    category: DepIssueCategory
    package: str
    message: str
    line_number: int = 0
    suggestion: str = ""


@dataclass
class DepHealthResult:
    """Result of a dependency health check."""

    manifest_file: str
    manifest_type: str  # "python", "node", "go", etc.
    issues: list[DepIssue] = field(default_factory=list)
    total_deps: int = 0
    pinned_deps: int = 0

    @property
    def has_errors(self) -> bool:
        return any(i.severity == DepIssueSeverity.ERROR for i in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(i.severity == DepIssueSeverity.WARNING for i in self.issues)

    @property
    def has_issues(self) -> bool:
        return len(self.issues) > 0

    @property
    def pinning_ratio(self) -> float:
        if self.total_deps == 0:
            return 1.0
        return self.pinned_deps / self.total_deps


# Known packages with security concerns or deprecation
KNOWN_VULNERABLE_PACKAGES = {
    # Python
    "pyyaml": {"below": "5.4", "reason": "Arbitrary code execution via yaml.load()"},
    "jinja2": {"below": "3.1.3", "reason": "XSS vulnerability in older versions"},
    "django": {"below": "4.2", "reason": "Multiple security fixes in 4.2+"},
    "flask": {"below": "2.3.0", "reason": "Security improvements in 2.3+"},
    "requests": {"below": "2.31.0", "reason": "Certificate verification bypass"},
    "cryptography": {"below": "41.0.0", "reason": "Multiple security fixes"},
    "pillow": {"below": "10.0.0", "reason": "Multiple buffer overflow fixes"},
    "urllib3": {"below": "2.0.0", "reason": "Cookie leak vulnerability"},
    "setuptools": {"below": "65.5.1", "reason": "Remote code execution risk"},
    # Node
    "lodash": {"below": "4.17.21", "reason": "Prototype pollution"},
    "axios": {"below": "1.6.0", "reason": "SSRF vulnerability"},
    "express": {"below": "4.18.0", "reason": "Open redirect vulnerability"},
    "jsonwebtoken": {"below": "9.0.0", "reason": "JWT verification bypass"},
    "minimist": {"below": "1.2.6", "reason": "Prototype pollution"},
    "node-fetch": {"below": "2.6.7", "reason": "Exposure of sensitive information"},
    "qs": {"below": "6.10.3", "reason": "Prototype pollution"},
    "semver": {"below": "7.5.2", "reason": "ReDoS vulnerability"},
}

DEPRECATED_PACKAGES = {
    # Python
    "nose": "Use pytest instead",
    "optparse": "Use argparse (stdlib) instead",
    "imp": "Use importlib instead",
    "distutils": "Use setuptools instead",
    "pkg_resources": "Use importlib.metadata instead",
    "mock": "Use unittest.mock (stdlib) instead",
    # Node
    "request": "Deprecated — use axios, node-fetch, or got",
    "querystring": "Use URLSearchParams (built-in)",
    "uuid": "Prefer crypto.randomUUID() (Node 19+)",
    "moment": "Unmaintained — use dayjs, date-fns, or Temporal",
    "chalk": "Consider picocolors for smaller bundle",
}

# Packages with restrictive licenses
COPYLEFT_PACKAGES = {
    "agpl-3.0", "gpl-2.0", "gpl-3.0", "lgpl-2.1", "lgpl-3.0",
    "eupl-1.1", "eupl-1.2", "osl-3.0", "sspl-1.0",
}


class DependencyHealthAnalyzer:
    """Analyzes dependency manifests for health issues."""

    # Map file names to manifest types
    MANIFEST_TYPES = {
        "requirements.txt": "python-requirements",
        "pyproject.toml": "python-pyproject",
        "Pipfile": "python-pipfile",
        "setup.py": "python-setup",
        "setup.cfg": "python-setup",
        "package.json": "node-package",
        "go.mod": "go-mod",
        "Cargo.toml": "rust-cargo",
        "Gemfile": "ruby-gemfile",
        "pom.xml": "java-maven",
        "build.gradle": "java-gradle",
    }

    def __init__(self, project_root: Path):
        self.project_root = project_root

    def analyze_file(self, file_path: str) -> DepHealthResult:
        """Analyze a dependency manifest file.

        Args:
            file_path: Relative or absolute path to the manifest file.

        Returns:
            DepHealthResult with issues found.
        """
        path = Path(file_path)
        if not path.is_absolute():
            path = self.project_root / path

        file_name = path.name
        manifest_type = self.MANIFEST_TYPES.get(file_name, "unknown")

        if not path.exists():
            return DepHealthResult(
                manifest_file=str(file_path),
                manifest_type=manifest_type,
            )

        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return DepHealthResult(
                manifest_file=str(file_path),
                manifest_type=manifest_type,
            )

        if manifest_type.startswith("python"):
            return self._analyze_python(content, file_path, manifest_type)
        elif manifest_type == "node-package":
            return self._analyze_node(content, file_path)
        elif manifest_type == "go-mod":
            return self._analyze_go(content, file_path)
        elif manifest_type == "rust-cargo":
            return self._analyze_cargo(content, file_path)
        else:
            return DepHealthResult(
                manifest_file=str(file_path),
                manifest_type=manifest_type,
            )

    def _analyze_python(
        self, content: str, file_path: str, manifest_type: str
    ) -> DepHealthResult:
        """Analyze Python dependency files."""
        result = DepHealthResult(
            manifest_file=str(file_path),
            manifest_type=manifest_type,
        )

        deps = self._extract_python_deps(content, manifest_type)
        result.total_deps = len(deps)

        for dep in deps:
            name = dep["name"].lower()
            version = dep.get("version", "")
            specifier = dep.get("specifier", "")
            line_num = dep.get("line", 0)

            # Check version pinning
            if self._is_pinned(specifier, version):
                result.pinned_deps += 1
            elif version or specifier:
                # Has a version but not pinned
                pass
            else:
                result.issues.append(DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.PINNING,
                    package=name,
                    message=f"'{name}' has no version constraint",
                    line_number=line_num,
                    suggestion=f"Pin to a specific version: {name}>=X.Y.Z",
                ))

            # Check known vulnerabilities
            vuln = KNOWN_VULNERABLE_PACKAGES.get(name)
            if vuln and version:
                if self._version_below(version, vuln["below"]):
                    result.issues.append(DepIssue(
                        severity=DepIssueSeverity.ERROR,
                        category=DepIssueCategory.VULNERABILITY,
                        package=name,
                        message=f"'{name}' {version} has known vulnerability: {vuln['reason']}",
                        line_number=line_num,
                        suggestion=f"Upgrade to {name}>={vuln['below']}",
                    ))

            # Check deprecated packages
            if name in DEPRECATED_PACKAGES:
                result.issues.append(DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.ABANDONED,
                    package=name,
                    message=f"'{name}' is deprecated/unmaintained",
                    line_number=line_num,
                    suggestion=DEPRECATED_PACKAGES[name],
                ))

        return result

    def _analyze_node(self, content: str, file_path: str) -> DepHealthResult:
        """Analyze package.json."""
        import json as json_mod

        result = DepHealthResult(
            manifest_file=str(file_path),
            manifest_type="node-package",
        )

        try:
            data = json_mod.loads(content)
        except (json_mod.JSONDecodeError, ValueError):
            return result

        all_deps: dict[str, str] = {}
        for section in ("dependencies", "devDependencies", "peerDependencies"):
            all_deps.update(data.get(section, {}))

        result.total_deps = len(all_deps)

        for name, version_spec in all_deps.items():
            name_lower = name.lower()

            # Check pinning
            if self._is_node_pinned(version_spec):
                result.pinned_deps += 1
            elif version_spec.startswith("*") or version_spec == "latest":
                result.issues.append(DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.PINNING,
                    package=name,
                    message=f"'{name}' uses wildcard version '{version_spec}'",
                    suggestion=f"Pin to a specific version range",
                ))

            # Check known vulnerabilities
            version = self._extract_node_version(version_spec)
            vuln = KNOWN_VULNERABLE_PACKAGES.get(name_lower)
            if vuln and version:
                if self._version_below(version, vuln["below"]):
                    result.issues.append(DepIssue(
                        severity=DepIssueSeverity.ERROR,
                        category=DepIssueCategory.VULNERABILITY,
                        package=name,
                        message=f"'{name}' {version_spec} has known vulnerability: {vuln['reason']}",
                        suggestion=f"Upgrade to {name}@>={vuln['below']}",
                    ))

            # Check deprecated
            if name_lower in DEPRECATED_PACKAGES:
                result.issues.append(DepIssue(
                    severity=DepIssueSeverity.WARNING,
                    category=DepIssueCategory.ABANDONED,
                    package=name,
                    message=f"'{name}' is deprecated/unmaintained",
                    suggestion=DEPRECATED_PACKAGES[name_lower],
                ))

        # Check for duplicate sections
        dep_names = set(data.get("dependencies", {}).keys())
        dev_dep_names = set(data.get("devDependencies", {}).keys())
        duplicates = dep_names & dev_dep_names
        for dup in duplicates:
            result.issues.append(DepIssue(
                severity=DepIssueSeverity.WARNING,
                category=DepIssueCategory.DUPLICATE,
                package=dup,
                message=f"'{dup}' appears in both dependencies and devDependencies",
                suggestion="Remove from one section",
            ))

        return result

    def _analyze_go(self, content: str, file_path: str) -> DepHealthResult:
        """Analyze go.mod."""
        result = DepHealthResult(
            manifest_file=str(file_path),
            manifest_type="go-mod",
        )

        # Extract require directives
        in_require = False
        for i, line in enumerate(content.split("\n"), 1):
            stripped = line.strip()

            if stripped.startswith("require ("):
                in_require = True
                continue
            if stripped == ")" and in_require:
                in_require = False
                continue

            if in_require or stripped.startswith("require "):
                match = re.match(r"(?:require\s+)?(\S+)\s+(v[\d.]+\S*)", stripped)
                if match:
                    result.total_deps += 1
                    # Go modules are always pinned
                    result.pinned_deps += 1

            # Check for replace directives (potential concern)
            if stripped.startswith("replace "):
                result.issues.append(DepIssue(
                    severity=DepIssueSeverity.INFO,
                    category=DepIssueCategory.PINNING,
                    package="(replace directive)",
                    message=f"Replace directive found — ensure this is intentional",
                    line_number=i,
                    suggestion="Replace directives should be temporary for local development",
                ))

        return result

    def _analyze_cargo(self, content: str, file_path: str) -> DepHealthResult:
        """Analyze Cargo.toml."""
        result = DepHealthResult(
            manifest_file=str(file_path),
            manifest_type="rust-cargo",
        )

        in_deps = False
        for i, line in enumerate(content.split("\n"), 1):
            stripped = line.strip()

            if re.match(r"\[(?:dev-)?dependencies\]", stripped):
                in_deps = True
                continue
            if stripped.startswith("[") and in_deps:
                in_deps = False
                continue

            if in_deps:
                match = re.match(r'(\w[\w-]*)\s*=\s*"([^"]*)"', stripped)
                if match:
                    name, version = match.group(1), match.group(2)
                    result.total_deps += 1
                    if self._is_pinned("==", version) or not any(
                        c in version for c in ("*", "^", "~")
                    ):
                        result.pinned_deps += 1
                    if "*" in version:
                        result.issues.append(DepIssue(
                            severity=DepIssueSeverity.WARNING,
                            category=DepIssueCategory.PINNING,
                            package=name,
                            message=f"'{name}' uses wildcard version '{version}'",
                            line_number=i,
                            suggestion="Pin to a specific version",
                        ))

        return result

    # --- Helper methods ---

    def _extract_python_deps(
        self, content: str, manifest_type: str
    ) -> list[dict]:
        """Extract dependency entries from Python manifest files."""
        deps = []

        if manifest_type == "python-requirements":
            for i, line in enumerate(content.split("\n"), 1):
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                dep = self._parse_requirements_line(line, i)
                if dep:
                    deps.append(dep)

        elif manifest_type == "python-pyproject":
            deps = self._extract_pyproject_deps(content)

        elif manifest_type == "python-pipfile":
            deps = self._extract_pipfile_deps(content)

        return deps

    def _parse_requirements_line(self, line: str, line_num: int) -> dict | None:
        """Parse a single requirements.txt line."""
        # Remove inline comments and environment markers
        line = re.split(r"\s*#", line)[0].strip()
        line = re.split(r"\s*;", line)[0].strip()

        if not line:
            return None

        # Match: package==1.0, package>=1.0, package~=1.0, package
        match = re.match(
            r"^([a-zA-Z0-9][a-zA-Z0-9._-]*)\s*(([><=!~]+)\s*([\d.a-zA-Z*]+))?",
            line,
        )
        if not match:
            return None

        name = match.group(1)
        specifier = match.group(3) or ""
        version = match.group(4) or ""

        return {
            "name": name,
            "version": version,
            "specifier": specifier,
            "line": line_num,
        }

    def _extract_pyproject_deps(self, content: str) -> list[dict]:
        """Extract deps from pyproject.toml [project] dependencies."""
        deps = []
        in_deps = False

        for i, line in enumerate(content.split("\n"), 1):
            stripped = line.strip()

            if stripped == "dependencies = [":
                in_deps = True
                continue
            if stripped == "]" and in_deps:
                in_deps = False
                continue

            if in_deps:
                # Match quoted dependency strings like "requests>=2.28.0"
                match = re.match(r'["\']([a-zA-Z0-9][a-zA-Z0-9._-]*)\s*([><=!~]+\s*[\d.a-zA-Z*]+)?', stripped)
                if match:
                    name = match.group(1)
                    constraint = match.group(2) or ""
                    specifier = ""
                    version = ""
                    if constraint:
                        spec_match = re.match(r"([><=!~]+)\s*([\d.a-zA-Z*]+)", constraint)
                        if spec_match:
                            specifier = spec_match.group(1)
                            version = spec_match.group(2)
                    deps.append({
                        "name": name,
                        "version": version,
                        "specifier": specifier,
                        "line": i,
                    })

        return deps

    def _extract_pipfile_deps(self, content: str) -> list[dict]:
        """Extract deps from Pipfile."""
        deps = []
        in_packages = False

        for i, line in enumerate(content.split("\n"), 1):
            stripped = line.strip()

            if stripped in ("[packages]", "[dev-packages]"):
                in_packages = True
                continue
            if stripped.startswith("[") and in_packages:
                in_packages = False
                continue

            if in_packages:
                match = re.match(r'(\w[\w-]*)\s*=\s*"([^"]*)"', stripped)
                if match:
                    name, version_spec = match.group(1), match.group(2)
                    version = version_spec.lstrip(">=<~!")
                    specifier = version_spec[:len(version_spec) - len(version)] if version else ""
                    deps.append({
                        "name": name,
                        "version": version,
                        "specifier": specifier,
                        "line": i,
                    })

        return deps

    def _is_pinned(self, specifier: str, version: str) -> bool:
        """Check if a version constraint is pinned (exact or narrow range)."""
        if specifier in ("==", "==="):
            return True
        if specifier == "~=" and version:
            return True  # Compatible release (~=1.4 allows 1.4.x)
        return False

    def _is_node_pinned(self, version_spec: str) -> bool:
        """Check if a node version spec is reasonably pinned."""
        if not version_spec:
            return False
        # Exact version or tilde/caret with major+minor
        if re.match(r"^\d+\.\d+\.\d+$", version_spec):
            return True
        if re.match(r"^[~^]\d+\.\d+\.\d+$", version_spec):
            return True  # ^1.2.3 or ~1.2.3 are reasonably pinned
        return False

    def _extract_node_version(self, version_spec: str) -> str:
        """Extract the base version number from a node version spec."""
        match = re.search(r"(\d+\.\d+\.?\d*)", version_spec)
        return match.group(1) if match else ""

    def _version_below(self, current: str, threshold: str) -> bool:
        """Simple version comparison: is current below threshold?

        Handles major.minor.patch format. Returns False if versions can't be parsed.
        """
        try:
            current_parts = [int(x) for x in current.split(".")[:3]]
            threshold_parts = [int(x) for x in threshold.split(".")[:3]]

            # Pad to equal length
            while len(current_parts) < 3:
                current_parts.append(0)
            while len(threshold_parts) < 3:
                threshold_parts.append(0)

            return current_parts < threshold_parts
        except (ValueError, TypeError):
            return False


def format_dep_health(result: DepHealthResult) -> str:
    """Format dependency health results for injection."""
    if not result.has_issues:
        return ""

    lines = [
        f"[CodeCradle Dependency Health] Analyzed '{result.manifest_file}' "
        f"({result.total_deps} deps, {result.pinned_deps} pinned, "
        f"{len(result.issues)} issue(s))",
    ]

    # Group by severity
    errors = [i for i in result.issues if i.severity == DepIssueSeverity.ERROR]
    warnings = [i for i in result.issues if i.severity == DepIssueSeverity.WARNING]
    infos = [i for i in result.issues if i.severity == DepIssueSeverity.INFO]

    if errors:
        lines.append(f"\n  ERRORS ({len(errors)}):")
        for issue in errors:
            loc = f" (line {issue.line_number})" if issue.line_number else ""
            lines.append(f"    - {issue.message}{loc}")
            if issue.suggestion:
                lines.append(f"      Fix: {issue.suggestion}")

    if warnings:
        lines.append(f"\n  WARNINGS ({len(warnings)}):")
        for issue in warnings:
            loc = f" (line {issue.line_number})" if issue.line_number else ""
            lines.append(f"    - {issue.message}{loc}")
            if issue.suggestion:
                lines.append(f"      Suggestion: {issue.suggestion}")

    if infos:
        lines.append(f"\n  INFO ({len(infos)}):")
        for issue in infos:
            lines.append(f"    - {issue.message}")

    # Pinning ratio warning
    if result.total_deps > 0 and result.pinning_ratio < 0.5:
        lines.append(
            f"\n  NOTE: Only {result.pinning_ratio:.0%} of dependencies are pinned. "
            "Consider pinning all deps for reproducible builds."
        )

    return "\n".join(lines)
