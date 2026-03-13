# CodeCradle

**A self-improving harness for Claude Code** — 12 pillars that learn from every interaction to make AI-assisted development safer, smarter, and more consistent.

CodeCradle wraps Claude Code with hooks that automatically enhance prompts, inject best practices, review changes, track interaction journeys, and learn from failures — creating a continuous improvement loop.

## The 12 Pillars

| # | Pillar | What it does |
|---|--------|-------------|
| P1 | **Input Enhancer** | Clarifies ambiguous requests and structures prompts before Claude processes them |
| P2 | **Context Injector** | Injects relevant best practices and preventive warnings based on the task |
| P3 | **Reviewer** | Validates changes against practices with adaptive review depth |
| P4 | **Journey Tracker** | Captures bug/fix interaction journeys in a local store for analysis |
| P5 | **Learning Engine** | Extracts patterns from failures and auto-generates preventive practices |
| P6 | **Code Integrity Analyzer** | Detects dead code, orphaned files, and frontend-backend disconnects |
| P7 | **Impact Radius** | Maps blast radius before changes are made |
| P8 | **Rollback Checkpoints** | Auto-snapshots per interaction for instant rollback |
| P9 | **Confidence Scoring** | Scores change risk to determine review intensity |
| P10 | **Context Intelligence** | Saves and re-injects context lost to compaction |
| P11 | **Implementation Library** | Discovers and adapts past implementations across projects |
| P12 | **Dependency Health** | Checks for vulnerabilities, abandoned packages, and license issues |

## How It Works

CodeCradle integrates with Claude Code via **hooks** — shell scripts that trigger Python handlers at key lifecycle events:

```
User submits prompt
  → P1: Enhance/clarify input
  → P2: Inject relevant practices
  → P8: Create rollback checkpoint
  → P10: Re-inject lost context

Claude processes and responds
  → P3+P9: Review changes with confidence scoring
  → P6: Check code integrity
  → P4+P5: Track journey + learn from outcome

Before compaction
  → P10: Save important context before it's lost
```

## Tech Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| Vector Store | [LEANN](https://github.com/leann-ai/leann) | Local embeddings with 97% storage savings |
| Graph DB | [Kuzu](https://kuzudb.com/) | Embeddable graph DB for code relationship modeling |
| RAG | [LlamaIndex](https://www.llamaindex.ai/) | Code-aware chunking and retrieval |
| Parsing | [tree-sitter](https://tree-sitter.github.io/) + [ast-grep](https://ast-grep.github.io/) | Structural code analysis |
| Embeddings | [Jina Code Embeddings v2](https://jina.ai/) | Code-specialized embedding model |
| Interface | MCP servers + Claude Code hooks | Native Claude Code integration |
| Config | [Pydantic](https://docs.pydantic.dev/) | Validated configuration models |
| CLI | [Click](https://click.palletsprojects.com/) + [Rich](https://rich.readthedocs.io/) | Terminal interface |

## Quick Start

### Prerequisites

- Python 3.11+
- Claude Code installed and configured

### Installation

```bash
# Clone the repository
git clone https://github.com/anthropics/codecradle.git
cd codecradle

# Install in development mode
pip install -e ".[dev]"
```

### Usage

```bash
# List all best practices in the bank
codecradle practices list

# Add a practice manually
codecradle practices add \
  -t "Always validate user input" \
  -c security \
  -p "Validate and sanitize all user input at system boundaries" \
  -w "Prevents injection attacks and data corruption"

# Import practices from a file
codecradle practices import practices.json

# Index practices into the vector store
codecradle practices index

# Index a codebase for retrieval
codecradle engine index .

# Search the retrieval engine
codecradle engine search "authentication middleware"

# View interaction journeys
codecradle journey list
codecradle journey stats

# Run the learning engine
codecradle journey learn

# Manage rollback checkpoints
codecradle checkpoint list
codecradle checkpoint rollback <checkpoint-id>

# Scan for reusable implementations
codecradle impl scan
codecradle impl search "pagination"
```

## Project Structure

```
src/codecradle/
  __init__.py           — Package metadata
  config.py             — Central configuration (Pydantic models)
  cli.py                — Click CLI with Rich output
  engine/               — Context & Retrieval Engine
    vector_store.py     — LEANN vector index
    graph_store.py      — Kuzu graph database
    indexer.py          — Code indexing pipeline
    retriever.py        — Hybrid vector+graph retrieval
  bank/                 — Best Practices Bank
    models.py           — Practice data models
    store.py            — File-based practice storage
    importer.py         — Import from JSON/Markdown
    indexer.py          — Index practices into vector store
  pillars/              — The 12 pillar implementations
    p01–p12             — One module per pillar
  hooks/                — Python hook handlers
    on_prompt_submit.py — UserPromptSubmit handler
    on_pre_tool_use.py  — PreToolUse handler (Write/Edit)
    on_post_tool_use.py — PostToolUse handler
    on_stop.py          — Stop handler
    on_pre_compact.py   — PreCompact handler
  mcp/                  — MCP server for Claude Code
hooks/                  — Shell scripts that invoke Python handlers
tests/                  — pytest test suite
```

## Hook Architecture

Each hook follows the pattern: **shell script** (`hooks/*.sh`) → **Python handler** (`src/codecradle/hooks/*.py`).

The Python handler:
1. Reads event JSON from stdin
2. Orchestrates relevant pillars
3. Returns response JSON to stdout
4. Exit code 0 = success, 2 = rejection with stderr message

### Hook Events

| Event | Trigger | Pillars |
|-------|---------|---------|
| `UserPromptSubmit` | User submits a prompt | P1, P2, P4, P8, P10 |
| `PreToolUse` | Before Write/Edit tools | P7 (Impact Radius) |
| `PostToolUse` | After Write/Edit tools | P12 (Dependency Health) |
| `Stop` | Claude finishes responding | P3, P4, P5, P6, P8, P9 |
| `PreCompact` | Before context compaction | P10 (Context Intelligence) |

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest tests/ -v

# Run linter
ruff check src/ tests/

# Run formatter
ruff format src/ tests/
```

## License

MIT
