"""PreCompact hook handler.

Invoked before context compaction (manual /compact or auto-triggered).
Orchestrates: P10 (Context Intelligence — save what's being compacted).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def handle(event: dict) -> dict:
    """Process the PreCompact event.

    Extracts key decisions, constraints, and context from the conversation
    summary before it gets compacted, saving them for future re-injection.
    """
    response: dict = {}

    try:
        cwd = event.get("cwd", "")
        summary = event.get("summary", "")

        if summary:
            saved_count = _save_context(cwd, summary)
            if saved_count > 0:
                sys.stderr.write(
                    f"[CodeCradle P10] Saved {saved_count} context entries before compaction\n"
                )
    except Exception as e:
        sys.stderr.write(f"[CodeCradle P10] Context save error: {e}\n")

    return response


def _save_context(cwd: str, summary: str) -> int:
    """Extract and save key context from the conversation summary."""
    from codecradle.pillars.p10_context_intelligence import ContextExtractor, ContextStore

    project_root = Path(cwd) if cwd else Path.cwd()
    storage_dir = project_root / ".codecradle"

    extractor = ContextExtractor()
    entries = extractor.extract(summary)

    if not entries:
        return 0

    store = ContextStore(storage_dir)
    return store.save_entries(entries)


def main() -> None:
    """Entry point when called from shell hook."""
    event = json.load(sys.stdin)
    result = handle(event)
    if result:
        json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
