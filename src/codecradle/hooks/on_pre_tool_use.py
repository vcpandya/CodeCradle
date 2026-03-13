"""PreToolUse hook handler.

Invoked AFTER Claude creates tool parameters, BEFORE the tool executes.
Orchestrates: P7 (Impact Radius).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def handle(event: dict) -> dict:
    """Process the PreToolUse event.

    For Write/Edit tools, computes the impact radius of the file being changed
    and injects it as additional context so Claude is aware of blast radius.
    """
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input", {})
    cwd = event.get("cwd", "")
    response: dict = {}

    # --- P7: Impact Radius (for Write/Edit operations) ---
    if tool_name in ("Write", "Edit"):
        file_path = tool_input.get("file_path", "")
        if file_path:
            try:
                impact_context = _run_impact_analysis(file_path, cwd)
                if impact_context:
                    response["hookSpecificOutput"] = {
                        "hookEventName": "PreToolUse",
                        "additionalContext": impact_context,
                    }
            except Exception as e:
                sys.stderr.write(f"[CodeCradle P7] Impact analysis error: {e}\n")

    return response


def _run_impact_analysis(file_path: str, cwd: str) -> str:
    """Run impact radius analysis on the target file."""
    from codecradle.pillars.p07_impact_radius import (
        ImpactAnalyzer,
        format_impact,
    )

    project_root = Path(cwd) if cwd else Path.cwd()

    # Convert absolute path to relative
    try:
        rel_path = str(Path(file_path).relative_to(project_root)).replace("\\", "/")
    except ValueError:
        # file_path is already relative or outside project
        rel_path = file_path.replace("\\", "/")

    # Try to use graph store if available
    graph_store = None
    try:
        from codecradle.config import load_config
        from codecradle.engine.graph_store import GraphStore

        config = load_config(project_root)
        if config.engine.kuzu_db_dir.exists():
            gs = GraphStore(config.engine.kuzu_db_dir)
            gs.initialize()
            if gs.is_ready:
                graph_store = gs
    except Exception:
        pass  # Graph store not available, use scan-based analysis

    analyzer = ImpactAnalyzer(project_root=project_root, graph_store=graph_store)
    result = analyzer.analyze(rel_path)

    return format_impact(result)


def main() -> None:
    """Entry point when called from shell hook."""
    event = json.load(sys.stdin)
    result = handle(event)
    if result:
        json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
