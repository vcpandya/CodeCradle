"""Tests for Pillar 10: Context Intelligence."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p10_context_intelligence import (
    ContextEntry,
    ContextExtractor,
    ContextStore,
    format_reinjection,
)


# --- ContextEntry tests ---


class TestContextEntry:
    def test_to_dict(self):
        entry = ContextEntry(
            id="ctx-abc12345",
            content="Use parameterized queries",
            category="decision",
            tags=["database", "security"],
        )
        d = entry.to_dict()
        assert d["id"] == "ctx-abc12345"
        assert d["category"] == "decision"
        assert "database" in d["tags"]

    def test_from_dict(self):
        data = {
            "id": "ctx-def67890",
            "content": "Auth uses JWT tokens",
            "category": "architecture",
            "tags": ["auth"],
            "file_paths": ["src/auth.py"],
            "timestamp": "2025-01-01T00:00:00",
            "session_id": "sess-123",
            "relevance_hits": 3,
        }
        entry = ContextEntry.from_dict(data)
        assert entry.id == "ctx-def67890"
        assert entry.relevance_hits == 3

    def test_from_dict_ignores_extra(self):
        data = {
            "id": "x",
            "content": "y",
            "category": "decision",
            "unknown_field": "ignored",
        }
        entry = ContextEntry.from_dict(data)
        assert entry.id == "x"

    def test_roundtrip(self):
        original = ContextEntry(
            id="ctx-rt",
            content="Always validate input",
            category="constraint",
            tags=["security"],
            file_paths=["src/api.py"],
            timestamp="2025-01-01T00:00:00",
            session_id="s1",
            relevance_hits=5,
        )
        restored = ContextEntry.from_dict(original.to_dict())
        assert restored.content == original.content
        assert restored.tags == original.tags
        assert restored.relevance_hits == original.relevance_hits


# --- ContextStore tests ---


class TestContextStore:
    def test_save_and_retrieve(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            entry = ContextEntry(
                id="ctx-1",
                content="Use parameterized SQL queries for database access",
                category="decision",
                tags=["database", "security"],
            )
            store.save_entry(entry)

            results = store.retrieve("database queries")
            assert len(results) > 0
            assert any("parameterized" in r.content for r in results)

    def test_deduplication(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            entry1 = ContextEntry(
                id="ctx-1", content="Use JWT for auth", category="decision"
            )
            entry2 = ContextEntry(
                id="ctx-2", content="Use JWT for auth", category="decision"
            )

            store.save_entry(entry1)
            store.save_entry(entry2)

            all_entries = store.list_all()
            assert len(all_entries) == 1

    def test_save_entries_bulk(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            entries = [
                ContextEntry(id=f"ctx-{i}", content=f"Context item number {i}", category="decision")
                for i in range(5)
            ]

            added = store.save_entries(entries)
            assert added == 5

            # Save same ones again — should add 0
            added = store.save_entries(entries)
            assert added == 0

    def test_retrieve_by_category(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            store.save_entry(ContextEntry(
                id="ctx-1", content="Always check auth tokens", category="constraint",
                tags=["auth"],
            ))
            store.save_entry(ContextEntry(
                id="ctx-2", content="We decided to use React for frontend", category="decision",
                tags=["frontend"],
            ))

            constraints = store.retrieve("auth", category="constraint")
            assert all(e.category == "constraint" for e in constraints)
            assert any("auth" in e.content.lower() for e in constraints)

    def test_retrieve_by_file_paths(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            store.save_entry(ContextEntry(
                id="ctx-1",
                content="The auth module handles all login and session management",
                category="file_note",
                file_paths=["src/auth/login.py"],
            ))

            results = store.retrieve("login auth")
            assert len(results) > 0

    def test_retrieve_by_tags(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            store.save_entry(ContextEntry(
                id="ctx-1",
                content="Database connection pool is limited to 10 connections",
                category="constraint",
                tags=["database", "performance"],
            ))

            results = store.retrieve("database")
            assert len(results) > 0

    def test_list_all_newest_first(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            for i in range(5):
                store.save_entry(ContextEntry(
                    id=f"ctx-{i}", content=f"Entry number {i} is unique",
                    category="decision",
                ))

            entries = store.list_all()
            assert len(entries) == 5
            # Newest first
            assert entries[0].id == "ctx-4"

    def test_cleanup(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            for i in range(10):
                store.save_entry(ContextEntry(
                    id=f"ctx-{i}", content=f"Unique entry content number {i}",
                    category="decision",
                ))

            removed = store.cleanup(keep=3)
            assert removed == 7
            assert len(store.list_all()) == 3

    def test_cleanup_no_op(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            store.save_entry(ContextEntry(
                id="ctx-1", content="only one entry here", category="decision"
            ))
            assert store.cleanup(keep=50) == 0

    def test_empty_store(self):
        with TemporaryDirectory() as tmpdir:
            store = ContextStore(Path(tmpdir))
            assert store.list_all() == []
            assert store.retrieve("anything") == []

    def test_persistence(self):
        with TemporaryDirectory() as tmpdir:
            store1 = ContextStore(Path(tmpdir))
            store1.save_entry(ContextEntry(
                id="ctx-persist", content="This should persist across instances",
                category="decision",
            ))

            store2 = ContextStore(Path(tmpdir))
            entries = store2.list_all()
            assert len(entries) == 1
            assert entries[0].id == "ctx-persist"


# --- ContextExtractor tests ---


class TestContextExtractor:
    def test_extracts_decisions(self):
        extractor = ContextExtractor()
        text = "After discussing options, we decided to use PostgreSQL instead of MongoDB for the user database."
        entries = extractor.extract(text)

        decisions = [e for e in entries if e.category == "decision"]
        assert len(decisions) > 0
        assert any("PostgreSQL" in e.content or "user database" in e.content for e in decisions)

    def test_extracts_constraints(self):
        extractor = ContextExtractor()
        text = "Important: the API must always validate JWT tokens before processing any request."
        entries = extractor.extract(text)

        constraints = [e for e in entries if e.category == "constraint"]
        assert len(constraints) > 0
        assert any("JWT" in e.content or "validate" in e.content for e in constraints)

    def test_extracts_error_fixes(self):
        extractor = ContextExtractor()
        text = "The fix was to add a null check before accessing the user.email property in the handler."
        entries = extractor.extract(text)

        fixes = [e for e in entries if e.category == "error_fix"]
        assert len(fixes) > 0
        assert any("null check" in e.content for e in fixes)

    def test_extracts_file_notes(self):
        extractor = ContextExtractor()
        text = "In src/auth/login.py handles all authentication including OAuth and SSO flows."
        entries = extractor.extract(text)

        notes = [e for e in entries if e.category == "file_note"]
        assert len(notes) > 0
        assert any("src/auth/login.py" in e.content for e in notes)

    def test_extracts_tags(self):
        extractor = ContextExtractor()
        tags = extractor._extract_tags("The database query needs a security review for auth tokens")
        assert "database" in tags
        assert "security" in tags
        assert "auth" in tags

    def test_filters_short_content(self):
        extractor = ContextExtractor()
        assert not extractor._is_meaningful("too short")
        assert extractor._is_meaningful("This is a meaningful piece of context about decisions")

    def test_filters_code_snippets(self):
        extractor = ContextExtractor()
        assert not extractor._is_meaningful("func(a, b, c)(d)(e)(f)")

    def test_extracts_file_paths(self):
        extractor = ContextExtractor()
        paths = extractor._extract_file_paths(
            "Modified src/auth.py and tests/test_auth.py for the login fix"
        )
        assert "src/auth.py" in paths
        assert "tests/test_auth.py" in paths

    def test_empty_text_no_entries(self):
        extractor = ContextExtractor()
        entries = extractor.extract("")
        assert entries == []

    def test_generic_text_no_entries(self):
        extractor = ContextExtractor()
        entries = extractor.extract("Hello world, how are you doing today?")
        assert entries == []

    def test_multiple_categories(self):
        extractor = ContextExtractor()
        text = (
            "We decided to use Redis for caching session tokens. "
            "Important: the cache must never store plaintext passwords. "
            "The fix was to add TTL expiry to all cache entries in the session handler."
        )
        entries = extractor.extract(text)

        categories = {e.category for e in entries}
        assert len(categories) >= 2  # Should have at least decision + constraint or fix

    def test_session_id_propagation(self):
        extractor = ContextExtractor()
        text = "We decided to use microservices for the new payment processing system."
        entries = extractor.extract(text, session_id="sess-456")

        assert all(e.session_id == "sess-456" for e in entries)


# --- Format tests ---


class TestFormatReinjection:
    def test_empty_returns_empty(self):
        assert format_reinjection([]) == ""

    def test_formats_decisions(self):
        entries = [
            ContextEntry(
                id="ctx-1",
                content="Use PostgreSQL for user data",
                category="decision",
                tags=["database"],
            ),
        ]
        formatted = format_reinjection(entries)
        assert "[CodeCradle Context Intelligence]" in formatted
        assert "Prior Decision" in formatted
        assert "PostgreSQL" in formatted
        assert "database" in formatted

    def test_formats_constraints(self):
        entries = [
            ContextEntry(
                id="ctx-2",
                content="Always validate JWT tokens",
                category="constraint",
                tags=["auth", "security"],
            ),
        ]
        formatted = format_reinjection(entries)
        assert "Constraint" in formatted
        assert "JWT" in formatted

    def test_formats_mixed(self):
        entries = [
            ContextEntry(id="ctx-1", content="Decision A", category="decision"),
            ContextEntry(id="ctx-2", content="Constraint B", category="constraint"),
            ContextEntry(id="ctx-3", content="Fix C was applied", category="error_fix"),
        ]
        formatted = format_reinjection(entries)
        assert "Prior Decision" in formatted
        assert "Constraint" in formatted
        assert "Prior Fix" in formatted


# --- Hook integration tests ---


class TestPreCompactHook:
    def test_saves_context_on_compaction(self):
        from codecradle.hooks.on_pre_compact import handle

        with TemporaryDirectory() as tmpdir:
            result = handle({
                "cwd": tmpdir,
                "summary": "We decided to use Redis for caching. Important: never cache sensitive user data.",
            })

            # Check context was saved
            store = ContextStore(Path(tmpdir) / ".codecradle")
            entries = store.list_all()
            assert len(entries) > 0

    def test_empty_summary_no_save(self):
        from codecradle.hooks.on_pre_compact import handle

        with TemporaryDirectory() as tmpdir:
            handle({"cwd": tmpdir, "summary": ""})

            store_file = Path(tmpdir) / ".codecradle" / "context_store.json"
            assert not store_file.exists()

    def test_returns_empty_response(self):
        from codecradle.hooks.on_pre_compact import handle

        result = handle({"cwd": "/tmp", "summary": ""})
        assert result == {}


class TestReinjectionInPromptSubmit:
    def test_reinjects_relevant_context(self):
        with TemporaryDirectory() as tmpdir:
            # Pre-populate context store
            store = ContextStore(Path(tmpdir) / ".codecradle")
            store.save_entry(ContextEntry(
                id="ctx-1",
                content="The auth system uses JWT tokens with 24h expiry for session management",
                category="decision",
                tags=["auth", "security"],
            ))
            store.save_entry(ContextEntry(
                id="ctx-2",
                content="Database queries must use parameterized statements to prevent injection",
                category="constraint",
                tags=["database", "security"],
            ))

            # Import and test re-injection
            from codecradle.hooks.on_prompt_submit import _reinject_context

            result = _reinject_context(tmpdir, "fix the auth login endpoint")
            assert "Context Intelligence" in result
            assert "auth" in result.lower()

    def test_no_context_returns_empty(self):
        with TemporaryDirectory() as tmpdir:
            from codecradle.hooks.on_prompt_submit import _reinject_context

            result = _reinject_context(tmpdir, "hello world")
            assert result == ""
