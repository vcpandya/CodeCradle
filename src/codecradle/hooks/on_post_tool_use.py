"""PostToolUse hook handler.

Invoked AFTER a tool completes successfully.
Orchestrates: P12 (Dependency Health Monitor).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Dependency manifest files to monitor
DEP_FILES = {
    "package.json",
    "package-lock.json",
    "requirements.txt",
    "Pipfile",
    "pyproject.toml",
    "go.mod",
    "Cargo.toml",
    "Gemfile",
    "pom.xml",
    "build.gradle",
    "setup.py",
    "setup.cfg",
}


def handle(event: dict) -> dict:
    """Process the PostToolUse event."""
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input", {})
    cwd = event.get("cwd", "")
    response: dict = {}

    # --- P12: Dependency Health Monitor ---
    if tool_name in ("Write", "Edit"):
        file_path = tool_input.get("file_path", "")
        file_name = Path(file_path).name if file_path else ""

        if file_name in DEP_FILES:
            try:
                dep_context = _run_dependency_check(file_path, cwd)
                if dep_context:
                    response["hookSpecificOutput"] = {
                        "hookEventName": "PostToolUse",
                        "additionalContext": dep_context,
                    }
            except Exception as e:
                sys.stderr.write(f"[CodeCradle P12] Dependency check error: {e}\n")

    return response


def _run_dependency_check(file_path: str, cwd: str) -> str:
    """Run dependency health analysis on the manifest file."""
    from codecradle.pillars.p12_dependency_health import (
        DependencyHealthAnalyzer,
        format_dep_health,
    )

    project_root = Path(cwd) if cwd else Path.cwd()
    analyzer = DependencyHealthAnalyzer(project_root=project_root)
    result = analyzer.analyze_file(file_path)

    return format_dep_health(result)


def main() -> None:
    """Entry point when called from shell hook."""
    event = json.load(sys.stdin)
    result = handle(event)
    if result:
        json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
