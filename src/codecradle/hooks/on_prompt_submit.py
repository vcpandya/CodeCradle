"""UserPromptSubmit hook handler.

Invoked when the user submits a prompt, BEFORE Claude processes it.
Orchestrates: P1 (Input Enhancer), P2 (Context Injector), P8 (Rollback), P10 (Context Re-injection).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys


def handle(event: dict) -> dict:
    """Process the UserPromptSubmit event.

    Args:
        event: Hook event data containing:
            - prompt: The user's submitted text
            - session_id: Current session identifier
            - cwd: Current working directory
            - permission_mode: Current permission level

    Returns:
        JSON response with additionalContext and/or decision.
    """
    prompt = event.get("prompt", "")
    cwd = event.get("cwd", "")
    response: dict = {}
    context_parts: list[str] = []

    # --- P1: Input Enhancer ---
    analysis = None
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key and prompt.strip():
        try:
            analysis = asyncio.run(_run_input_enhancer(prompt, cwd, api_key))

            if analysis.needs_clarification:
                from codecradle.pillars.p01_input_enhancer import format_clarification_block

                # Check if user explicitly wants to skip clarification
                if "proceed anyway" in prompt.lower():
                    pass  # Skip blocking, continue with what we have
                else:
                    return {
                        "decision": "block",
                        "reason": format_clarification_block(analysis),
                    }

            # For clear prompts, add structured context
            if analysis.structured_request and analysis.structured_request != prompt:
                from codecradle.pillars.p01_input_enhancer import format_structured_context

                context_parts.append(format_structured_context(analysis))

        except Exception as e:
            # If enhancer fails, don't block the user — log and continue
            sys.stderr.write(f"[CodeCradle P1] Input enhancer error: {e}\n")

    # --- P4: Journey Tracker (start) ---
    try:
        _start_journey(cwd, prompt)
    except Exception as e:
        sys.stderr.write(f"[CodeCradle P4] Journey start error: {e}\n")

    # --- P8: Rollback Checkpoint ---
    try:
        _create_rollback_checkpoint(cwd, prompt)
    except Exception as e:
        sys.stderr.write(f"[CodeCradle P8] Checkpoint error: {e}\n")

    # --- P10: Context Re-injection ---
    try:
        reinjected = _reinject_context(cwd, prompt)
        if reinjected:
            context_parts.append(reinjected)
    except Exception as e:
        sys.stderr.write(f"[CodeCradle P10] Context re-injection error: {e}\n")

    # --- P2: Context Injector ---
    analysis_for_p2 = analysis if (api_key and prompt.strip()) else None

    try:
        injection_context = _run_context_injector(prompt, cwd, analysis_for_p2)
        if injection_context:
            context_parts.append(injection_context)
    except Exception as e:
        sys.stderr.write(f"[CodeCradle P2] Context injector error: {e}\n")

    # Assemble response
    if context_parts:
        response["hookSpecificOutput"] = {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": "\n\n---\n\n".join(context_parts),
        }

    return response


def _run_context_injector(prompt: str, cwd: str, analysis=None) -> str:
    """Run the context injector to retrieve relevant best practices."""
    from pathlib import Path

    from codecradle.bank.store import PracticeStore
    from codecradle.config import load_config
    from codecradle.pillars.p02_context_injector import ContextInjector, format_injection

    config = load_config(Path(cwd) if cwd else None)
    store = PracticeStore(config.bank.practices_dir)

    # Check if bank has any practices before proceeding
    if not store.list_all():
        return ""

    # Initialize vector store if available
    vector_store = None
    try:
        from codecradle.engine.vector_store import VectorStore

        vs = VectorStore(config.engine.leann_index_dir, config.engine.embedding_model)
        if config.engine.leann_index_dir.exists():
            vs.initialize()
            if vs.is_ready:
                vector_store = vs
    except Exception:
        pass  # Vector store not available, use keyword/category matching only

    injector = ContextInjector(store=store, vector_store=vector_store)
    result = injector.inject(prompt, analysis)

    return format_injection(result)


def _start_journey(cwd: str, prompt: str) -> None:
    """Start a new journey entry for this interaction."""
    from pathlib import Path

    from codecradle.pillars.p04_journey_tracker import JourneyStore

    project_root = Path(cwd) if cwd else Path.cwd()
    store = JourneyStore(project_root / ".codecradle")
    entry = store.start_journey(prompt=prompt)
    sys.stderr.write(f"[CodeCradle P4] Journey {entry.id} started\n")


def _reinject_context(cwd: str, prompt: str) -> str:
    """Retrieve and format relevant saved context for re-injection."""
    from pathlib import Path

    from codecradle.pillars.p10_context_intelligence import (
        ContextStore,
        format_reinjection,
    )

    project_root = Path(cwd) if cwd else Path.cwd()
    storage_dir = project_root / ".codecradle"

    if not (storage_dir / "context_store.json").exists():
        return ""

    store = ContextStore(storage_dir)
    entries = store.retrieve(prompt, max_results=3)

    if not entries:
        return ""

    # Bump hit counts
    for entry in entries:
        entry.relevance_hits += 1

    return format_reinjection(entries)


def _create_rollback_checkpoint(cwd: str, prompt: str) -> None:
    """Create a rollback checkpoint before Claude processes the prompt."""
    from pathlib import Path

    from codecradle.pillars.p08_rollback import CheckpointManager

    project_root = Path(cwd) if cwd else Path.cwd()
    manager = CheckpointManager(project_root)
    cp = manager.create(prompt=prompt)
    if cp:
        sys.stderr.write(f"[CodeCradle P8] Checkpoint {cp.id} created\n")


async def _run_input_enhancer(prompt: str, cwd: str, api_key: str):
    """Run the input enhancer asynchronously."""
    from codecradle.pillars.p01_input_enhancer import InputEnhancer

    enhancer = InputEnhancer(api_key=api_key)
    analysis = await enhancer.analyze(prompt, cwd)

    # If clear, also run enhancement for richer context
    if not analysis.needs_clarification and not enhancer._is_trivial(prompt):
        enhanced = await enhancer.enhance(prompt, cwd)
        if enhanced:
            analysis.structured_request = enhanced

    return analysis


def main() -> None:
    """Entry point when called from shell hook."""
    event = json.load(sys.stdin)
    result = handle(event)
    if result:
        json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
