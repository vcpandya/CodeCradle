"""Stop hook handler.

Invoked when Claude Code finishes responding.
Orchestrates: P3 (Reviewer), P9 (Confidence Scoring), P6 (Code Integrity).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def handle(event: dict) -> dict:
    """Process the Stop event.

    Reviews the changes Claude made against best practices,
    checks code integrity, and computes confidence score.
    """
    stop_hook_active = event.get("stop_hook_active", False)
    response: dict = {}

    # Prevent infinite loops — if we already triggered a continuation, don't do it again
    if stop_hook_active:
        return response

    try:
        cwd = event.get("cwd", "")
        project_root = Path(cwd) if cwd else Path.cwd()

        context_parts: list[str] = []
        has_blockers = False
        blocker_text = ""

        # --- P3 + P9: Reviewer with Confidence Scoring ---
        review_output = _run_reviewer(project_root)
        if review_output is not None:
            review_result, review_formatted = review_output

            if review_result.should_block:
                has_blockers = True
                blocker_text = review_formatted
            elif review_result.findings:
                context_parts.append(review_formatted)

            # --- P6: Code Integrity Analyzer ---
            # Use the same change profile from the reviewer
            if review_result.change_profile and review_result.change_profile.total_files > 0:
                integrity_output = _run_integrity_check(
                    project_root,
                    review_result.change_profile.all_affected_files,
                )
                if integrity_output:
                    integrity_result, integrity_formatted = integrity_output

                    if integrity_result.has_issues:
                        # Errors in integrity are blockers
                        has_blockers = True
                        blocker_text = (
                            blocker_text + "\n\n" + integrity_formatted
                            if blocker_text else integrity_formatted
                        )
                    elif integrity_result.findings:
                        context_parts.append(integrity_formatted)

        # --- P4+P5: Complete journey and run learning ---
        try:
            _complete_journey(project_root, review_output, has_blockers)
        except Exception as e:
            sys.stderr.write(f"[CodeCradle P4/P5] Journey/learning error: {e}\n")

        # --- P8: Update checkpoint outcome ---
        try:
            _update_checkpoint_outcome(project_root, has_blockers)
        except Exception as e:
            sys.stderr.write(f"[CodeCradle P8] Checkpoint outcome error: {e}\n")

        # Return decision
        if has_blockers:
            return {
                "decision": "block",
                "reason": blocker_text,
            }

        if context_parts:
            response["hookSpecificOutput"] = {
                "hookEventName": "Stop",
                "additionalContext": "\n\n---\n\n".join(context_parts),
            }

    except Exception as e:
        sys.stderr.write(f"[CodeCradle Stop] Error: {e}\n")

    return response


def _run_reviewer(project_root: Path):
    """Run the reviewer and return (ReviewResult, formatted_string) or None."""
    from codecradle.bank.store import PracticeStore
    from codecradle.config import load_config
    from codecradle.pillars.p03_reviewer import Reviewer, format_review

    config = load_config(project_root)
    store = PracticeStore(config.bank.practices_dir)

    reviewer = Reviewer(store=store, project_root=project_root)
    result = reviewer.review()

    # Don't output anything if no files changed and no findings
    if result.change_profile and result.change_profile.total_files == 0:
        return None

    formatted = format_review(result)
    return result, formatted


def _complete_journey(project_root: Path, review_output, has_blockers: bool) -> None:
    """Complete the current journey and trigger learning."""
    from codecradle.pillars.p04_journey_tracker import JourneyOutcome, JourneyStore

    store = JourneyStore(project_root / ".codecradle")
    pending = store.get_latest_pending()
    if not pending:
        return

    # Determine outcome
    outcome = JourneyOutcome.BLOCKED if has_blockers else JourneyOutcome.SUCCESS

    # Extract review data
    review_findings = []
    confidence_score = 0.0
    risk_level = ""
    files_changed: list[str] = []
    blocker_count = 0
    warning_count = 0

    if review_output is not None:
        review_result, _ = review_output
        review_findings = [
            {"category": f.category, "severity": f.severity.value, "message": f.message}
            for f in review_result.findings
        ]
        blocker_count = len(review_result.blockers)
        warning_count = len(review_result.warnings)

        if review_result.confidence:
            confidence_score = review_result.confidence.score
            risk_level = review_result.confidence.risk_level.value

        if review_result.change_profile:
            files_changed = review_result.change_profile.changed_files

    store.complete_journey(
        journey_id=pending.id,
        outcome=outcome,
        files_changed=files_changed,
        review_findings=review_findings,
        blocker_count=blocker_count,
        warning_count=warning_count,
        confidence_score=confidence_score,
        risk_level=risk_level,
    )

    sys.stderr.write(f"[CodeCradle P4] Journey {pending.id} completed: {outcome}\n")

    # --- P5: Run learning on failures ---
    if outcome == JourneyOutcome.BLOCKED and blocker_count > 0:
        try:
            _run_learning(project_root)
        except Exception as e:
            sys.stderr.write(f"[CodeCradle P5] Learning error: {e}\n")


def _run_learning(project_root: Path) -> None:
    """Run the learning engine to extract patterns from failures."""
    from codecradle.bank.store import PracticeStore
    from codecradle.config import load_config
    from codecradle.pillars.p04_journey_tracker import JourneyStore
    from codecradle.pillars.p05_learning_engine import LearningEngine

    config = load_config(project_root)
    journey_store = JourneyStore(project_root / ".codecradle")
    practice_store = PracticeStore(config.bank.practices_dir)

    engine = LearningEngine(journey_store, practice_store)
    report = engine.analyze(lookback=20)

    if report.practices_generated > 0:
        sys.stderr.write(
            f"[CodeCradle P5] Generated {report.practices_generated} preventive practice(s)\n"
        )


def _update_checkpoint_outcome(project_root: Path, has_blockers: bool) -> None:
    """Mark the latest checkpoint based on whether blockers were found."""
    from codecradle.pillars.p08_rollback import CheckpointManager

    manager = CheckpointManager(project_root)
    if has_blockers:
        manager.mark_latest_failure()
    else:
        manager.mark_latest_success()


def _run_integrity_check(project_root: Path, changed_files: list[str]):
    """Run integrity analysis and return (IntegrityResult, formatted_string) or None."""
    from codecradle.pillars.p06_code_integrity import (
        CodeIntegrityAnalyzer,
        format_integrity,
    )

    analyzer = CodeIntegrityAnalyzer(project_root=project_root)
    result = analyzer.analyze_changed_files(changed_files)

    if not result.findings:
        return None

    formatted = format_integrity(result)
    return result, formatted


def main() -> None:
    """Entry point when called from shell hook."""
    event = json.load(sys.stdin)
    result = handle(event)
    if result:
        json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
