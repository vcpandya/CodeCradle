#!/usr/bin/env bash
# Claude Code hook: UserPromptSubmit
# Pipes stdin (event JSON) to the Python handler and returns its output
python -m codecradle.hooks.on_prompt_submit
