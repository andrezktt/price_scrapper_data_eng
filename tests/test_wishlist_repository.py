"""Unit tests for WishlistRepository CRUD operations and SQL migration runner."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from app.db import run_migrations
from app.validators import ValidationError, build_wishlist_input
from app.wishlist_repository import DuplicateUrlError, ItemNotFoundError, WishlistRepository


class _FakeUniqueViolation(Exception):
    pgcode = "23505"


class _FakeCursor:
    def __init__(self, store: dict[str, object]) -> None:
        self._store = store
        self.rowcount = 0
        self._result_one = None
        self._result_all: list[tuple[object, ...]] = []

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        executed: list[tuple[str, tuple[object, ...] | None]] = self._store["executed"]  # type: ignore[assignment]
        executed.append((query, params))

        if self._store.get("raise_unique"):
            raise _FakeUniqueViolation("duplicate key value violates unique constraint")

        if "INSERT INTO wishlist" in query:
            now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
            assert params is not None
            self._result_one = (1, params[0], params[1], params[2], params[3], params[4], params[5], params[6], now, now)
        elif "UPDATE wishlist" in query:
            self._result_one = self._store.get("update_row")
        elif "DELETE FROM wishlist" in query:
            self.rowcount = int(self._store.get("delete_rowcount", 1))  # type: ignore[arg-type]
        elif "SELECT" in query:
            self._result_all = list(self._store.get("select_rows", []))  # type: ignore[arg-type]
            self._result_one = self._result_all[0] if self._result_all else None

    def fetchone(self):
        return self._result_one

    def fetchall(self):
        return self._result_all


class _FakeConnection:
    def __init__(self, store: dict[str, object]) -> None:
        self._store = store
        self.closed = False

    def __enter__(self) -> "_FakeConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._store)

    def close(self) -> None:
        self.closed = True


class TestWishlistRepository(unittest.TestCase):
    def _make_repo(self, **store_overrides: object) -> tuple[WishlistRepository, dict[str, object]]:
        store: dict[str, object] = {"executed": [], **store_overrides}
        repo = WishlistRepository(conn_factory=lambda: _FakeConnection(store))
        return repo, store

    def test_create_item_persists_and_returns_wishlist_item(self) -> None:
        repo, store = self._make_repo()
        payload = build_wishlist_input(
            product_name="Kindle Paperwhite",
            url="https://www.amazon.com.br/dp/B09TMN58KL",
            target_price="699,90",
            currency="BRL",
            active=True,
        )
        created = repo.create_item(payload)
        self.assertEqual(created.id, 1)
        self.assertEqual(created.source, "amazon")
        self.assertEqual(created.external_product_id, "B09TMN58KL")
        self.assertEqual(created.target_price, Decimal("699.90"))
        self.assertEqual(len(store["executed"]), 1)  # type: ignore[arg-type]

    def test_create_item_raises_duplicate_url_error_on_pgcode_23505(self) -> None:
        repo, _ = self._make_repo(raise_unique=True)
        payload = build_wishlist_input(
            product_name="Mouse MX Master",
            url="https://pt.aliexpress.com/item/1005006123456789.html",
            target_price=350,
            currency="BRL",
        )
        with self.assertRaises(DuplicateUrlError):
            repo.create_item(payload)

    def test_list_items_applies_source_active_and_search_filters(self) -> None:
        now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
        rows = [
            (
                2,
                "Fone Anker",
                "aliexpress",
                "1005006123456789",
                "https://pt.aliexpress.com/item/1005006123456789.html",
                Decimal("199.90"),
                "BRL",
                True,
                now,
                now,
            )
        ]
        repo, store = self._make_repo(select_rows=rows)
        items = repo.list_items(source="aliexpress", active_only=True, search="Anker")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].product_name, "Fone Anker")

        query, params = store["executed"][0]  # type: ignore[index]
        self.assertIn("source = %s", query)
        self.assertIn("active = TRUE", query)
        self.assertIn("ILIKE %s", query)
        self.assertEqual(params, ("aliexpress", "%Anker%", "%Anker%", "%Anker%"))

    def test_update_item_validates_and_raises_not_found(self) -> None:
        repo, _ = self._make_repo(update_row=None)
        with self.assertRaises(ValidationError):
            repo.update_item(1, "Produto", -5, "BRL", True)
        with self.assertRaises(ItemNotFoundError):
            repo.update_item(999, "Produto", 150, "BRL", True)

    def test_toggle_active_and_delete_item(self) -> None:
        now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
        updated_row = (
            1,
            "Kindle",
            "amazon",
            "B09TMN58KL",
            "https://www.amazon.com.br/dp/B09TMN58KL",
            Decimal("699.90"),
            "BRL",
            False,
            now,
            now,
        )
        repo, _ = self._make_repo(update_row=updated_row, delete_rowcount=1)
        toggled = repo.toggle_active(1, False)
        self.assertFalse(toggled.active)
        self.assertTrue(repo.delete_item(1))

    def test_run_migrations_executes_sql_files_in_lexical_order(self) -> None:
        store: dict[str, object] = {"executed": []}
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "002_second.sql").write_text("SELECT 2;", encoding="utf-8")
            (tmp_path / "001_first.sql").write_text("SELECT 1;", encoding="utf-8")
            applied = run_migrations(
                conn_factory=lambda: _FakeConnection(store),
                migrations_dir=tmp_path,
            )
        self.assertEqual(applied, ["001_first.sql", "002_second.sql"])
        executed = store["executed"]  # type: ignore[assignment]
        self.assertEqual([q for q, _ in executed], ["SELECT 1;", "SELECT 2;"])


if __name__ == "__main__":
    unittest.main()
