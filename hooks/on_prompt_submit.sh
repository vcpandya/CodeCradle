#!/usr/bin/env bash
# Claude Code hook: UserPromptSubmit
# Pipes stdin (event JSON) to the Python handler and returns its output
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHONPATH="$PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" python -m codecradle.hooks.on_prompt_submit
