"""Tests for Pillar 11: Reusable Implementation Library."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from codecradle.pillars.p11_implementation_library import (
    CodeSnippet,
    Implementation,
    ImplementationExtractor,
    ImplementationStore,
    format_implementation,
    format_implementation_for_injection,
    format_implementation_list,
)


# --- CodeSnippet tests ---


class TestCodeSnippet:
    def test_to_dict(self):
        s = CodeSnippet(file_path="src/auth.py", language="python", code="pass")
        d = s.to_dict()
        assert d["file_path"] == "src/auth.py"
        assert d["language"] == "python"

    def test_from_dict(self):
        s = CodeSnippet.from_dict(
            {"file_path": "app.ts", "language": "typescript", "code": "x", "description": "desc"}
        )
        assert s.file_path == "app.ts"
        assert s.description == "desc"

    def test_from_dict_ignores_extra(self):
        s = CodeSnippet.from_dict(
            {"file_path": "a.py", "language": "python", "code": "x", "extra": "ignored"}
        )
        assert s.file_path == "a.py"

    def test_roundtrip(self):
        s = CodeSnippet(file_path="f.py", language="python", code="def foo(): pass", description="foo")
        restored = CodeSnippet.from_dict(s.to_dict())
        assert restored.code == s.code
        assert restored.description == s.description


# --- Implementation tests ---


class TestImplementation:
    def test_to_dict(self):
        impl = Implementation(
            id="impl-1",
            title="OAuth Login",
            description="OAuth2 social login",
            tags=["auth", "oauth"],
            snippets=[CodeSnippet("auth.py", "python", "code")],
        )
        d = impl.to_dict()
        assert d["id"] == "impl-1"
        assert len(d["snippets"]) == 1

    def test_from_dict(self):
        data = {
            "id": "impl-2",
            "title": "Stripe Payment",
            "description": "Payment flow",
            "tags": ["payment"],
            "category": "payment",
            "snippets": [{"file_path": "pay.py", "language": "python", "code": "x"}],
            "dependencies": ["stripe"],
        }
        impl = Implementation.from_dict(data)
        assert impl.id == "impl-2"
        assert len(impl.snippets) == 1
        assert impl.snippets[0].file_path == "pay.py"

    def test_from_dict_ignores_extra(self):
        data = {
            "id": "impl-3",
            "title": "Test",
            "description": "d",
            "unknown_field": "ignored",
        }
        impl = Implementation.from_dict(data)
        assert impl.id == "impl-3"

    def test_roundtrip(self):
        impl = Implementation(
            id="impl-rt",
            title="Cache Layer",
            description="Redis caching",
            tags=["cache", "redis"],
            category="cache",
            snippets=[
                CodeSnippet("cache.py", "python", "import redis", "cache module"),
                CodeSnippet("config.py", "python", "REDIS_URL='...'", "config"),
            ],
            dependencies=["redis"],
            usage_count=5,
        )
        restored = Implementation.from_dict(impl.to_dict())
        assert restored.title == impl.title
        assert len(restored.snippets) == 2
        assert restored.usage_count == 5


# --- ImplementationStore tests ---


class TestImplementationStore:
    def _make_impl(self, id: str = "impl-1", title: str = "Test", **kwargs) -> Implementation:
        return Implementation(id=id, title=title, description="desc", **kwargs)

    def test_save_and_get(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            impl = self._make_impl()
            store.save(impl)

            loaded = store.get("impl-1")
            assert loaded is not None
            assert loaded.title == "Test"

    def test_get_nonexistent(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            assert store.get("nope") is None

    def test_save_updates_existing(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.save(self._make_impl(title="v1"))
            store.save(self._make_impl(title="v2"))

            loaded = store.get("impl-1")
            assert loaded.title == "v2"
            assert len(store.list_all()) == 1

    def test_delete(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.save(self._make_impl())
            assert store.delete("impl-1") is True
            assert store.get("impl-1") is None

    def test_delete_nonexistent(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            assert store.delete("nope") is False

    def test_list_all(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.save(self._make_impl("impl-1", "A", usage_count=3))
            store.save(self._make_impl("impl-2", "B", usage_count=10))
            store.save(self._make_impl("impl-3", "C", usage_count=1))

            results = store.list_all()
            assert len(results) == 3
            # Sorted by usage_count descending
            assert results[0].id == "impl-2"
            assert results[2].id == "impl-3"

    def test_list_all_filter_category(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.save(self._make_impl("impl-1", category="auth"))
            store.save(self._make_impl("impl-2", category="payment"))
            store.save(self._make_impl("impl-3", category="auth"))

            results = store.list_all(category="auth")
            assert len(results) == 2

    def test_list_all_limit(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            for i in range(10):
                store.save(self._make_impl(f"impl-{i}"))
            assert len(store.list_all(limit=3)) == 3

    def test_increment_usage(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.save(self._make_impl(usage_count=0))
            assert store.increment_usage("impl-1") is True
            assert store.get("impl-1").usage_count == 1

    def test_increment_usage_nonexistent(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            assert store.increment_usage("nope") is False

    def test_persistence(self):
        with TemporaryDirectory() as tmpdir:
            store1 = ImplementationStore(Path(tmpdir))
            store1.save(self._make_impl())

            store2 = ImplementationStore(Path(tmpdir))
            assert store2.get("impl-1") is not None

    def test_corrupted_json(self):
        with TemporaryDirectory() as tmpdir:
            store = ImplementationStore(Path(tmpdir))
            store.storage_file.write_text("not json", encoding="utf-8")
            assert store.list_all() == []


# --- Search tests ---


class TestImplementationSearch:
    def _store_with_data(self, tmpdir: str) -> ImplementationStore:
        store = ImplementationStore(Path(tmpdir))
        store.save(Implementation(
            id="impl-oauth",
            title="OAuth Login Flow",
            description="Social login with Google and GitHub",
            tags=["auth", "oauth", "google"],
            category="auth",
            snippets=[CodeSnippet("auth.py", "python", "code", "OAuth handler")],
            dependencies=["requests-oauthlib"],
        ))
        store.save(Implementation(
            id="impl-stripe",
            title="Stripe Payment Setup",
            description="Checkout and billing integration",
            tags=["payment", "stripe"],
            category="payment",
            snippets=[CodeSnippet("pay.py", "python", "code", "Stripe checkout")],
            dependencies=["stripe"],
        ))
        store.save(Implementation(
            id="impl-email",
            title="Email OTP Verification",
            description="Send OTP codes via email for verification",
            tags=["email", "otp", "verification"],
            category="email",
            snippets=[CodeSnippet("otp.py", "python", "code", "OTP sender")],
            dependencies=["sendgrid"],
        ))
        return store

    def test_search_by_title(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("OAuth")
            assert len(results) >= 1
            assert results[0].id == "impl-oauth"

    def test_search_by_tag(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("stripe")
            assert len(results) >= 1
            assert results[0].id == "impl-stripe"

    def test_search_by_category(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("email")
            assert len(results) >= 1
            assert results[0].id == "impl-email"

    def test_search_by_dependency(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("sendgrid")
            assert len(results) >= 1
            assert results[0].id == "impl-email"

    def test_search_by_description(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("billing")
            assert len(results) >= 1
            assert results[0].id == "impl-stripe"

    def test_search_no_results(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("kubernetes")
            assert len(results) == 0

    def test_search_max_results(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("auth email payment", max_results=2)
            assert len(results) <= 2

    def test_search_with_category_filter(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("auth", category="payment")
            # "auth" doesn't match payment category items well
            assert all(r.category == "payment" for r in results)

    def test_search_snippet_description(self):
        with TemporaryDirectory() as tmpdir:
            store = self._store_with_data(tmpdir)
            results = store.search("checkout")
            assert len(results) >= 1
            # "Stripe checkout" is in snippet description
            assert results[0].id == "impl-stripe"


# --- ImplementationExtractor tests ---


class TestImplementationExtractor:
    def test_scan_finds_auth_pattern(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            src = root / "src"
            src.mkdir()
            (src / "auth.py").write_text("class LoginHandler:\n    pass\n")

            extractor = ImplementationExtractor(root, "test-project")
            impls = extractor.scan()

            assert len(impls) >= 1
            categories = [i.category for i in impls]
            assert "auth" in categories

    def test_scan_finds_payment_pattern(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            src = root / "src"
            src.mkdir()
            (src / "checkout.py").write_text("class StripeCheckout:\n    pass\n")

            extractor = ImplementationExtractor(root, "test-project")
            impls = extractor.scan()

            categories = [i.category for i in impls]
            assert "payment" in categories

    def test_scan_skips_excluded_dirs(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            nm = root / "node_modules" / "pkg"
            nm.mkdir(parents=True)
            (nm / "auth.py").write_text("class LoginHandler:\n    pass\n")

            extractor = ImplementationExtractor(root)
            impls = extractor.scan()
            assert len(impls) == 0

    def test_scan_empty_project(self):
        with TemporaryDirectory() as tmpdir:
            extractor = ImplementationExtractor(Path(tmpdir))
            assert extractor.scan() == []

    def test_extract_from_files(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "handler.py").write_text("import requests\n\ndef handle(): pass\n")

            extractor = ImplementationExtractor(root, "myproject")
            impl = extractor.extract_from_files(
                file_paths=["handler.py"],
                title="Request Handler",
                description="HTTP handler",
                tags=["http"],
            )

            assert impl is not None
            assert impl.title == "Request Handler"
            assert len(impl.snippets) == 1
            assert "requests" in impl.dependencies
            assert impl.source_project == "myproject"

    def test_extract_from_nonexistent_files(self):
        with TemporaryDirectory() as tmpdir:
            extractor = ImplementationExtractor(Path(tmpdir))
            impl = extractor.extract_from_files(
                file_paths=["nope.py"],
                title="Nothing",
            )
            assert impl is None

    def test_extract_detects_python_deps(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "app.py").write_text(
                "import flask\nfrom sqlalchemy import create_engine\nimport os\n"
            )

            extractor = ImplementationExtractor(root)
            impl = extractor.extract_from_files(["app.py"], title="App")

            assert "flask" in impl.dependencies
            assert "sqlalchemy" in impl.dependencies
            # os is stdlib, should be excluded
            assert "os" not in impl.dependencies

    def test_extract_detects_js_deps(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "app.js").write_text(
                "import express from 'express';\n"
                "const stripe = require('stripe');\n"
                "import { foo } from './local';\n"
            )

            extractor = ImplementationExtractor(root)
            impl = extractor.extract_from_files(["app.js"], title="JS App")

            assert "express" in impl.dependencies
            assert "stripe" in impl.dependencies
            # local imports should not appear
            assert "./local" not in impl.dependencies

    def test_extract_detects_scoped_npm_packages(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "app.ts").write_text(
                "import Stripe from '@stripe/stripe-js';\n"
            )

            extractor = ImplementationExtractor(root)
            impl = extractor.extract_from_files(["app.ts"], title="TS App")

            assert "@stripe/stripe-js" in impl.dependencies

    def test_detect_category_from_title(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "x.py").write_text("pass")

            extractor = ImplementationExtractor(root)
            impl = extractor.extract_from_files(
                ["x.py"], title="OAuth2 Login Integration"
            )
            assert impl.category == "auth"

    def test_detect_category_fallback_general(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "x.py").write_text("pass")

            extractor = ImplementationExtractor(root)
            impl = extractor.extract_from_files(
                ["x.py"], title="Something Else Entirely"
            )
            assert impl.category == "general"

    def test_detect_language(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name, lang in [
                ("a.py", "python"),
                ("b.js", "javascript"),
                ("c.ts", "typescript"),
                ("d.go", "go"),
                ("e.rs", "rust"),
            ]:
                (root / name).write_text("code")

            extractor = ImplementationExtractor(root)
            for name, lang in [
                ("a.py", "python"),
                ("b.js", "javascript"),
                ("c.ts", "typescript"),
                ("d.go", "go"),
                ("e.rs", "rust"),
            ]:
                impl = extractor.extract_from_files([name], title="test")
                assert impl.snippets[0].language == lang

    def test_scan_multiple_categories(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "auth.py").write_text("class OAuthHandler:\n    pass\n")
            (root / "pay.py").write_text("class StripePayment:\n    pass\n")
            (root / "cache.py").write_text("class RedisCache:\n    pass\n")

            extractor = ImplementationExtractor(root, "multi")
            impls = extractor.scan()

            categories = {i.category for i in impls}
            assert "auth" in categories
            assert "payment" in categories
            assert "cache" in categories


# --- Formatting tests ---


class TestFormatting:
    def test_format_implementation(self):
        impl = Implementation(
            id="impl-1",
            title="OAuth Login",
            description="Social login flow",
            tags=["auth", "oauth"],
            category="auth",
            snippets=[CodeSnippet("a.py", "python", "x")],
            dependencies=["requests"],
            usage_count=5,
        )
        formatted = format_implementation(impl)
        assert "impl-1" in formatted
        assert "OAuth Login" in formatted
        assert "auth" in formatted
        assert "Uses: 5" in formatted
        assert "requests" in formatted

    def test_format_empty_list(self):
        assert "No implementations" in format_implementation_list([])

    def test_format_list(self):
        impls = [
            Implementation(id=f"impl-{i}", title=f"Impl {i}", description="d")
            for i in range(3)
        ]
        formatted = format_implementation_list(impls)
        assert "Reusable Implementations" in formatted
        assert "impl-0" in formatted
        assert "impl-2" in formatted

    def test_format_for_injection_empty(self):
        assert format_implementation_for_injection([]) == ""

    def test_format_for_injection(self):
        impls = [
            Implementation(
                id="impl-1",
                title="OAuth Flow",
                description="Login via Google",
                source_project="myapp",
                dependencies=["google-auth"],
                setup_notes="Configure OAuth credentials",
                snippets=[
                    CodeSnippet("auth.py", "python", "class OAuth:\n    pass\n", "OAuth class"),
                ],
            ),
        ]
        formatted = format_implementation_for_injection(impls)
        assert "Implementation Library" in formatted
        assert "OAuth Flow" in formatted
        assert "myapp" in formatted
        assert "google-auth" in formatted
        assert "Configure OAuth" in formatted
        assert "auth.py" in formatted

    def test_format_for_injection_limits_to_3(self):
        impls = [
            Implementation(id=f"impl-{i}", title=f"Impl {i}", description="d",
                           snippets=[CodeSnippet("f.py", "python", "code")])
            for i in range(5)
        ]
        formatted = format_implementation_for_injection(impls)
        assert "Impl 0" in formatted
        assert "Impl 2" in formatted
        assert "Impl 4" not in formatted

    def test_format_for_injection_truncates_code(self):
        long_code = "\n".join([f"line {i}" for i in range(30)])
        impls = [
            Implementation(
                id="impl-long",
                title="Long Code",
                description="d",
                snippets=[CodeSnippet("f.py", "python", long_code)],
            ),
        ]
        formatted = format_implementation_for_injection(impls)
        assert "lines total" in formatted
