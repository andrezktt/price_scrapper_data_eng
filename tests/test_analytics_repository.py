"""Unit tests for Etapa 6 AnalyticsRepository and formatting helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import unittest

from app.analytics_repository import (
    AlertLogRow,
    AnalyticsRepository,
    compute_alert_status_counts,
    format_brl,
    format_currency,
    format_pct,
)


class _FakeCursor:
    def __init__(self, rows=None, single_row=None):
        self._rows = rows or []
        self._single_row = single_row
        self.executed: list[tuple[str, object]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=None) -> None:
        self.executed.append((sql, params))

    def fetchone(self):
        return self._single_row

    def fetchall(self):
        return list(self._rows)


class _FakeConn:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor
        self.closed = False

    def cursor(self) -> _FakeCursor:
        return self._cursor

    def close(self) -> None:
        self.closed = True


class TestAnalyticsHelpers(unittest.TestCase):
    def test_format_helpers_handle_br_currency_percentages_and_none(self) -> None:
        self.assertEqual(format_brl(Decimal("1299.90")), "R$ 1.299,90")
        self.assertEqual(format_currency(Decimal("72.85"), "USD"), "US$ 72,85")
        self.assertEqual(format_brl(None), "-")
        self.assertEqual(format_pct(Decimal("18.5")), "+18,50%")
        self.assertEqual(format_pct(Decimal("-4.25")), "-4,25%")
        self.assertEqual(format_pct(None), "-")

    def test_compute_alert_status_counts(self) -> None:
        now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        rows = [
            AlertLogRow(1, "amazon:A", 1, "P1", "amazon", Decimal("100"), Decimal("110"), Decimal("130"), Decimal("23.08"), "both", "msg", "sent", "1", None, now),
            AlertLogRow(2, "amazon:B", 2, "P2", "amazon", Decimal("200"), Decimal("210"), Decimal("250"), Decimal("20.00"), "both", "msg", "dry_run", None, None, now),
            AlertLogRow(3, "aliexpress:1", 3, "P3", "aliexpress", Decimal("50"), Decimal("55"), Decimal("70"), Decimal("28.57"), "both", "msg", "failed", None, "HTTP 401", now),
        ]
        self.assertEqual(
            compute_alert_status_counts(rows),
            {"total": 3, "sent": 1, "dry_run": 1, "failed": 1},
        )


class TestAnalyticsRepository(unittest.TestCase):
    def test_get_dashboard_kpis_parses_row_and_handles_empty_db(self) -> None:
        ts = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        cursor = _FakeCursor(single_row=(5, 4, 4, 2, 18, 1, Decimal("22.50"), ts))
        conn = _FakeConn(cursor)
        repo = AnalyticsRepository(conn_factory=lambda: conn)

        kpis = repo.get_dashboard_kpis()
        self.assertTrue(conn.closed)
        self.assertEqual(kpis.total_wishlist, 5)
        self.assertEqual(kpis.active_wishlist, 4)
        self.assertEqual(kpis.active_promos, 2)
        self.assertEqual(kpis.alerts_last_24h, 1)
        self.assertEqual(kpis.best_discount_pct, Decimal("22.50"))
        self.assertEqual(kpis.last_collection_at, ts)

        # Empty DB case
        empty_cursor = _FakeCursor(single_row=(0, 0, 0, 0, 0, 0, None, None))
        empty_repo = AnalyticsRepository(conn_factory=lambda: _FakeConn(empty_cursor))
        empty_kpis = empty_repo.get_dashboard_kpis()
        self.assertEqual(empty_kpis.total_wishlist, 0)
        self.assertIsNone(empty_kpis.best_discount_pct)
        self.assertIsNone(empty_kpis.last_collection_at)

    def test_list_promo_opportunities_applies_filters_and_maps_rows(self) -> None:
        ts = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        sample_row = (
            "amazon:B0C59BVJ3N",
            1,
            "Garrafa Owala",
            "amazon",
            "B0C59BVJ3N",
            "https://www.amazon.com.br/dp/B0C59BVJ3N",
            True,
            Decimal("240.00"),
            Decimal("250.00"),
            Decimal("300.00"),
            Decimal("235.00"),
            Decimal("320.00"),
            10,
            Decimal("20.00"),
            Decimal("4.00"),
            True,
            True,
            True,
            ts,
            ts,
        )
        cursor = _FakeCursor(rows=[sample_row])
        repo = AnalyticsRepository(conn_factory=lambda: _FakeConn(cursor))

        rows = repo.list_promo_opportunities(
            source="amazon",
            only_promos=True,
            only_active=True,
            search="Owala",
        )
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].is_promo_opportunity)
        self.assertEqual(rows[0].current_price_brl, Decimal("240.00"))

        sql, params = cursor.executed[0]
        self.assertIn("source = %s", sql)
        self.assertIn("is_promo_opportunity = TRUE", sql)
        self.assertIn("active = TRUE", sql)
        self.assertEqual(params, ["amazon", "%Owala%", "%Owala%", "%Owala%"])

    def test_get_price_history_applies_days_filter(self) -> None:
        ts = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        cursor = _FakeCursor(
            rows=[
                (
                    "evt-1",
                    "amazon:B0C59BVJ3N",
                    "Garrafa Owala",
                    "amazon",
                    Decimal("269.87"),
                    Decimal("269.87"),
                    "BRL",
                    Decimal("1.0000"),
                    "Em estoque",
                    "playwright",
                    ts,
                )
            ]
        )
        repo = AnalyticsRepository(conn_factory=lambda: _FakeConn(cursor))
        points = repo.get_price_history("amazon:B0C59BVJ3N", days=30)

        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].price_brl, Decimal("269.87"))
        sql, params = cursor.executed[0]
        self.assertIn("INTERVAL '1 day'", sql)
        self.assertEqual(params, ["amazon:B0C59BVJ3N", 30])

    def test_list_alert_history_applies_filters_and_clamps_limit(self) -> None:
        ts = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        cursor = _FakeCursor(
            rows=[
                (
                    10,
                    "amazon:B0C59BVJ3N",
                    1,
                    "Garrafa Owala",
                    "amazon",
                    Decimal("240.00"),
                    Decimal("250.00"),
                    Decimal("300.00"),
                    Decimal("20.00"),
                    "both",
                    "<b>Oferta</b>",
                    "sent",
                    "991",
                    None,
                    ts,
                )
            ]
        )
        repo = AnalyticsRepository(conn_factory=lambda: _FakeConn(cursor))
        alerts = repo.list_alert_history(status="sent", source="amazon", limit=9999)

        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].telegram_message_id, "991")
        sql, params = cursor.executed[0]
        self.assertIn("status = %s", sql)
        self.assertIn("source = %s", sql)
        self.assertEqual(params, ["sent", "amazon", 500])

    def test_theme_tokens_and_css_for_dark_and_light_modes(self) -> None:
        from app.theme import build_theme_css, get_theme_tokens

        dark = get_theme_tokens("dark")
        light = get_theme_tokens("light")
        fallback = get_theme_tokens("unknown")

        self.assertEqual(dark, fallback)
        self.assertEqual(dark["color_scheme"], "dark")
        self.assertEqual(light["color_scheme"], "light")
        self.assertEqual(light["page_bg"], "#FFFFFF")
        self.assertIn(dark["page_bg"], build_theme_css("dark"))
        self.assertIn(light["page_bg"], build_theme_css("light"))


if __name__ == "__main__":
    unittest.main()
