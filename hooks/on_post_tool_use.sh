#!/usr/bin/env bash
# Claude Code hook: PostToolUse (Write, Edit on dependency files)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHONPATH="$PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" python -m codecradle.hooks.on_post_tool_use
