# CodeCradle — Development Guidelines

## Project Overview
CodeCradle is a self-improving harness for Claude Code with 12 pillars, a Context & Retrieval Engine (LEANN + Kuzu), and a Best Practices Bank.

## Architecture
- **Language:** Python 3.11+
- **Vector Store:** LEANN (local, 97% storage savings)
- **Graph DB:** Kuzu (embeddable, Cypher queries)
- **RAG:** LlamaIndex with code-aware chunking
- **Parsing:** tree-sitter + ast-grep
- **Interface:** MCP servers + Claude Code hooks

## Project Structure
```
src/codecradle/
  config.py         — Central configuration (Pydantic models)
  cli.py            — Click CLI with Rich output
  engine/           — Context & Retrieval Engine (LEANN, Kuzu, indexer, retriever)
  bank/             — Best Practices Bank (models, store, importer)
  pillars/          — The 12 pillar implementations
  hooks/            — Claude Code hook handlers (stdin JSON → stdout JSON)
  mcp/              — MCP server for Claude Code integration
hooks/              — Shell scripts that invoke Python hook handlers
practices/          — Best practices storage (curated/, generated/, community/)
journeys/           — Local git repo for interaction journey tracking
```

## Hook Architecture
Each hook is: shell script (hooks/*.sh) → Python handler (src/codecradle/hooks/*.py)
- Reads event JSON from stdin
- Returns response JSON to stdout
- Exit code 0 = success, 2 = rejection with stderr message

## Code Standards
- Use Pydantic for all data models
- Type hints on all functions
- Use `from __future__ import annotations` in all modules
- Async where I/O is involved (httpx, file operations at scale)
- Click for CLI, Rich for output formatting
- Tests in tests/ using pytest

## Static Best Practices (always applied)

### Performance
- Debounce user input before API calls (300-500ms based on API latency)
- Implement client-side caching for repeated queries
- Throttle high-frequency operations (max 1 req/sec for search)
- Use pagination for list endpoints; never return unbounded results
- Lazy load non-critical resources

### API Design
- All endpoints must be idempotent where applicable
- Use batch requests to reduce network overhead
- Version APIs from day one (/v1/)
- Return consistent error response format
- Implement rate limiting on all public endpoints

### Security
- Validate and sanitize all user input at system boundaries
- Never store secrets in code or config files
- Use parameterized queries (no string concatenation for SQL/Cypher)
- Implement CORS with explicit allowed origins
- Use CSP headers for frontend applications
- Auth tokens: short-lived access + refresh token pattern

### UI/UX
- Show loading states for operations >200ms
- Provide clear error feedback with actionable messages
- Support keyboard navigation and accessibility
- Implement optimistic updates where safe
- Debounce search/filter inputs

### Testing
- Write tests alongside code, not after
- Integration tests for critical paths (auth, payments, data mutations)
- Test error paths, not just happy paths
- Mock external services only, never mock internal code in integration tests
- Test edge cases: empty input, max length, special characters, concurrent access

### Code Structure
- Single responsibility: one function does one thing
- Prefer composition over inheritance
- Consistent error handling patterns within a module
- No dead code — delete unused functions, don't comment them out

### Operational
- Structured logging (JSON) with correlation IDs
- Health check endpoints for all services
- Graceful degradation when dependencies are unavailable
- Monitor response latency at p50, p95, p99

### Data
- Validate data at ingestion, not retrieval
- Use transactions for multi-step mutations
- Schema migrations must be backwards-compatible
- Always have a rollback plan for migrations
