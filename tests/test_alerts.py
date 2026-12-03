"""Unit tests for Etapa 5 Telegram alert rules, 24h idempotency, client, and dispatcher."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json
import unittest

from alerts.rules import (
    AlertHistoryRecord,
    PromoOpportunity,
    evaluate_alert_trigger,
    format_brl,
    format_telegram_message,
    should_suppress_alert,
)
from alerts.service import dispatch_promo_alerts
from alerts.telegram_client import TelegramClient, TelegramSendResult


def _sample_opportunity(
    product_id: str = "amazon:B0C59BVJ3N",
    current_price: str = "240.00",
    target_price: str = "250.00",
    avg_30d: str = "300.00",
    min_hist: str = "230.00",
) -> PromoOpportunity:
    curr = Decimal(current_price)
    tgt = Decimal(target_price)
    avg = Decimal(avg_30d)
    disc_avg = ((avg - curr) / avg * Decimal("100")).quantize(Decimal("0.01"))
    disc_tgt = ((tgt - curr) / tgt * Decimal("100")).quantize(Decimal("0.01"))
    return PromoOpportunity(
        product_id=product_id,
        wishlist_id=1,
        product_name="Garrafa Owala <946ml> & Tampa",
        source="amazon",
        url="https://www.amazon.com.br/dp/B0C59BVJ3N?tag=test&ref=1",
        active=True,
        current_price_brl=curr,
        target_price_brl=tgt,
        avg_price_30d_brl=avg,
        min_price_historical_brl=Decimal(min_hist),
        discount_vs_avg_30d_pct=disc_avg,
        discount_vs_target_pct=disc_tgt,
        last_collected_at=datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc),
    )


class _FakeAlertRepository:
    def __init__(self, opportunities: list[PromoOpportunity], history: list[AlertHistoryRecord] | None = None):
        self.opportunities = opportunities
        self.history: list[AlertHistoryRecord] = list(history or [])
        self.recorded_calls: list[dict] = []
        self.schema_ensured = False

    def ensure_schema(self) -> None:
        self.schema_ensured = True

    def list_active_opportunities(self) -> list[PromoOpportunity]:
        return list(self.opportunities)

    def list_recent_alerts(self, window_hours: int) -> list[AlertHistoryRecord]:
        return list(self.history)

    def record_alert(
        self,
        opportunity: PromoOpportunity,
        trigger_reason: str,
        message_text: str,
        result: TelegramSendResult,
        sent_at: datetime,
    ) -> None:
        self.recorded_calls.append(
            {
                "product_id": opportunity.product_id,
                "alerted_price": opportunity.current_price_brl,
                "trigger_reason": trigger_reason,
                "status": result.status,
                "sent_at": sent_at,
            }
        )
        self.history.append(
            AlertHistoryRecord(
                product_id=opportunity.product_id,
                alerted_price=opportunity.current_price_brl,
                sent_at=sent_at,
                status=result.status,
            )
        )


class TestAlertRules(unittest.TestCase):
    def test_evaluate_alert_trigger_all_branches(self) -> None:
        self.assertEqual(
            evaluate_alert_trigger(Decimal("240.00"), Decimal("250.00"), Decimal("300.00")),
            "both",
        )
        self.assertEqual(
            evaluate_alert_trigger(Decimal("250.00"), Decimal("250.00"), Decimal("260.00")),
            "below_target",
        )
        self.assertEqual(
            evaluate_alert_trigger(Decimal("255.00"), Decimal("200.00"), Decimal("300.00")),
            "below_30d_avg_15pct",
        )
        self.assertIsNone(
            evaluate_alert_trigger(Decimal("260.00"), Decimal("250.00"), Decimal("300.00"))
        )

    def test_idempotency_suppresses_same_price_band_within_24h(self) -> None:
        now = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)
        recent = [
            AlertHistoryRecord(
                product_id="amazon:B0C59BVJ3N",
                alerted_price=Decimal("250.00"),
                sent_at=now - timedelta(hours=6),
                status="sent",
            )
        ]

        # Exact same price -> suppressed
        self.assertTrue(should_suppress_alert("amazon:B0C59BVJ3N", Decimal("250.00"), recent, now=now))
        # Within 2% band (250 * 0.98 = 245.00) -> suppressed
        self.assertTrue(should_suppress_alert("amazon:B0C59BVJ3N", Decimal("245.50"), recent, now=now))
        # Price rebounded higher within 24h -> suppressed
        self.assertTrue(should_suppress_alert("amazon:B0C59BVJ3N", Decimal("260.00"), recent, now=now))
        # Meaningful additional price drop below band (< 245.00) -> NOT suppressed
        self.assertFalse(should_suppress_alert("amazon:B0C59BVJ3N", Decimal("240.00"), recent, now=now))
        # Different product -> NOT suppressed
        self.assertFalse(should_suppress_alert("aliexpress:4000283772010", Decimal("250.00"), recent, now=now))

    def test_idempotency_expires_after_24h_and_ignores_failed_attempts(self) -> None:
        now = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)
        old_and_failed = [
            AlertHistoryRecord(
                product_id="amazon:B0C59BVJ3N",
                alerted_price=Decimal("250.00"),
                sent_at=now - timedelta(hours=25),
                status="sent",
            ),
            AlertHistoryRecord(
                product_id="amazon:B0C59BVJ3N",
                alerted_price=Decimal("250.00"),
                sent_at=now - timedelta(hours=1),
                status="failed",
            ),
        ]
        self.assertFalse(
            should_suppress_alert("amazon:B0C59BVJ3N", Decimal("250.00"), old_and_failed, now=now)
        )

    def test_format_brl_and_html_escaping(self) -> None:
        self.assertEqual(format_brl(Decimal("1299.9")), "R$ 1.299,90")
        msg = format_telegram_message(_sample_opportunity(), "both")
        self.assertIn("Garrafa Owala &lt;946ml&gt; &amp; Tampa", msg)
        self.assertIn("R$ 240,00", msg)
        self.assertIn("https://www.amazon.com.br/dp/B0C59BVJ3N?tag=test&amp;ref=1", msg)


class TestTelegramClientAndDispatcher(unittest.TestCase):
    def test_client_uses_dry_run_without_credentials(self) -> None:
        client = TelegramClient(bot_token="", chat_id="")
        self.assertTrue(client.is_dry_run)
        result = client.send_message("hello")
        self.assertEqual(result.status, "dry_run")

    def test_client_sends_and_parses_telegram_message_id(self) -> None:
        class _FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self) -> bytes:
                return json.dumps({"ok": True, "result": {"message_id": 98765}}).encode("utf-8")

        captured = {}

        def _fake_urlopen(req, timeout=15):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return _FakeResponse()

        client = TelegramClient(bot_token="123:SECRET", chat_id="555", urlopen_fn=_fake_urlopen)
        result = client.send_message("<b>Oferta</b>")
        self.assertEqual(result.status, "sent")
        self.assertEqual(result.telegram_message_id, "98765")
        self.assertEqual(captured["payload"]["chat_id"], "555")
        self.assertEqual(captured["payload"]["parse_mode"], "HTML")

    def test_client_masks_token_on_network_error(self) -> None:
        def _failing_urlopen(req, timeout=15):
            raise RuntimeError("Connection failed for https://api.telegram.org/bot123:SECRET/sendMessage")

        client = TelegramClient(bot_token="123:SECRET", chat_id="555", urlopen_fn=_failing_urlopen)
        result = client.send_message("test")
        self.assertEqual(result.status, "failed")
        self.assertNotIn("123:SECRET", result.error_message or "")

    def test_dispatcher_enforces_idempotency_across_two_runs(self) -> None:
        now = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)
        eligible = _sample_opportunity("amazon:B0C59BVJ3N", "240.00", "250.00", "300.00")
        not_eligible = _sample_opportunity("aliexpress:4000283772010", "290.00", "250.00", "300.00")

        repo = _FakeAlertRepository([eligible, not_eligible])
        client = TelegramClient(bot_token="", chat_id="")

        first = dispatch_promo_alerts(repo, client, now=now)
        self.assertTrue(repo.schema_ensured)
        self.assertEqual(first["evaluated"], 2)
        self.assertEqual(first["dry_run"], 1)
        self.assertEqual(first["not_eligible"], 1)
        self.assertEqual(first["suppressed"], 0)

        # Second run 2 hours later at same price band -> suppressed
        second = dispatch_promo_alerts(repo, client, now=now + timedelta(hours=2))
        self.assertEqual(second["dry_run"], 0)
        self.assertEqual(second["suppressed"], 1)
        self.assertEqual(second["not_eligible"], 1)


if __name__ == "__main__":
    unittest.main()
