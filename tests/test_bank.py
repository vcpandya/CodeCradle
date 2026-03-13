"""Tests for the Best Practices Bank."""

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.bank.importer import PracticeImporter
from codecradle.bank.models import Practice, PracticeCategory, PracticeSourceType
from codecradle.bank.store import PracticeStore


class TestPracticeModel:
    def test_create_practice(self):
        p = Practice(
            category=PracticeCategory.PERFORMANCE,
            title="Debounce search API calls",
            practice="Add 300-500ms debounce delay before sending search requests",
            why="Prevents server overload from incomplete query keypresses",
            context_triggers=["search", "typeahead", "autocomplete"],
            tags=["frontend", "api", "performance"],
        )
        assert p.id
        assert p.category == PracticeCategory.PERFORMANCE
        assert p.confidence == 0.5
        assert p.success_rate == 0.0

    def test_confidence_update(self):
        p = Practice(
            category=PracticeCategory.SECURITY,
            title="Test practice",
            practice="Do the thing",
            why="Because",
        )
        p.applied_count = 20
        p.success_count = 18
        p.failure_count = 2
        p.update_confidence()

        assert p.confidence > 0.8
        assert p.success_rate == 0.9


class TestPracticeStore:
    def test_save_and_load(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))
            p = Practice(
                category=PracticeCategory.API_DESIGN,
                title="Use batch requests",
                practice="Consolidate multiple small requests into single payload",
                why="Reduces network overhead",
            )
            store.save(p)
            loaded = store.load(p.id)

            assert loaded is not None
            assert loaded.title == p.title
            assert loaded.category == PracticeCategory.API_DESIGN

    def test_list_by_category(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))

            store.save(Practice(
                category=PracticeCategory.PERFORMANCE,
                title="P1", practice="X", why="Y",
            ))
            store.save(Practice(
                category=PracticeCategory.SECURITY,
                title="P2", practice="X", why="Y",
            ))
            store.save(Practice(
                category=PracticeCategory.PERFORMANCE,
                title="P3", practice="X", why="Y",
            ))

            perf = store.list_all(category=PracticeCategory.PERFORMANCE)
            assert len(perf) == 2

            all_p = store.list_all()
            assert len(all_p) == 3

    def test_delete(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))
            p = Practice(
                category=PracticeCategory.TESTING,
                title="Test", practice="X", why="Y",
            )
            store.save(p)
            assert store.delete(p.id)
            assert store.load(p.id) is None

    def test_find_by_triggers(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))

            store.save(Practice(
                category=PracticeCategory.PERFORMANCE,
                title="Debounce",
                practice="X", why="Y",
                context_triggers=["search", "typeahead"],
            ))
            store.save(Practice(
                category=PracticeCategory.SECURITY,
                title="Sanitize",
                practice="X", why="Y",
                context_triggers=["user input", "form"],
            ))

            matches = store.find_by_triggers(["search"])
            assert len(matches) == 1
            assert matches[0].title == "Debounce"

    def test_stats(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))
            store.save(Practice(
                category=PracticeCategory.PERFORMANCE,
                title="P1", practice="X", why="Y",
                applied_count=10, success_count=8,
            ))
            stats = store.stats()
            assert stats["total_practices"] == 1
            assert stats["total_applied"] == 10


class TestPracticeImporter:
    def test_manual_import(self):
        with TemporaryDirectory() as tmpdir:
            store = PracticeStore(Path(tmpdir))
            importer = PracticeImporter(store)

            p = importer.from_manual(
                title="Rate limit APIs",
                practice="Limit to 100 req/min per user",
                why="Prevent abuse and ensure fair usage",
                category=PracticeCategory.API_DESIGN,
                tags=["api", "security"],
                triggers=["rate limit", "throttle"],
            )

            assert p.source_type == PracticeSourceType.CURATED
            assert store.load(p.id) is not None
