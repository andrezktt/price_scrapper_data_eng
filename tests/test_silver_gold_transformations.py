"""Unit tests for Silver & Gold Medallion transformation rules and contracts."""

from __future__ import annotations

from decimal import Decimal
import unittest

from spark_jobs.transformations import (
    build_medallion_paths,
    build_product_id,
    clean_monetary_string,
    convert_to_brl,
    detect_currency,
    evaluate_promo_opportunity,
    normalize_external_product_id,
)


class TestSilverTransformations(unittest.TestCase):
    def test_clean_monetary_string_handles_br_us_and_compact_formats(self) -> None:
        self.assertEqual(clean_monetary_string("R$ 1.299,90", "BRL"), Decimal("1299.90"))
        self.assertEqual(clean_monetary_string("R$269,87", "BRL"), Decimal("269.87"))
        self.assertEqual(clean_monetary_string("US$ 1,299.90", "USD"), Decimal("1299.90"))
        self.assertEqual(clean_monetary_string("$64.99", "USD"), Decimal("64.99"))
        self.assertEqual(clean_monetary_string("R$ 1.299", "BRL"), Decimal("1299.00"))
        self.assertEqual(clean_monetary_string("250", "BRL"), Decimal("250.00"))

    def test_clean_monetary_string_rejects_invalid_or_non_positive(self) -> None:
        for invalid in (None, "", "Indisponível", "R$ 0,00", "R$ -10,00"):
            with self.subTest(invalid=invalid):
                self.assertIsNone(clean_monetary_string(invalid, "BRL"))

    def test_detect_currency_uses_symbol_first_then_hint(self) -> None:
        self.assertEqual(detect_currency("R$ 1.299,90", "USD"), "BRL")
        self.assertEqual(detect_currency("US$ 49.90", "BRL"), "USD")
        self.assertEqual(detect_currency("$49.90", "BRL"), "USD")
        self.assertEqual(detect_currency("49.90", "USD"), "USD")
        self.assertEqual(detect_currency("49,90", None), "BRL")

    def test_convert_to_brl_applies_fx_rate_for_usd_and_unity_for_brl(self) -> None:
        brl_price, brl_rate = convert_to_brl(Decimal("269.87"), "BRL", Decimal("5.50"))
        self.assertEqual(brl_price, Decimal("269.87"))
        self.assertEqual(brl_rate, Decimal("1.0000"))

        usd_price, usd_rate = convert_to_brl(Decimal("100.00"), "USD", Decimal("5.50"))
        self.assertEqual(usd_price, Decimal("550.00"))
        self.assertEqual(usd_rate, Decimal("5.5000"))

    def test_normalize_external_product_id_and_build_product_id(self) -> None:
        asin = normalize_external_product_id(
            "amazon",
            "b0c59bvj3n",
            "https://www.amazon.com.br/dp/B0C59BVJ3N",
        )
        self.assertEqual(asin, "B0C59BVJ3N")
        self.assertEqual(build_product_id("amazon", asin, 1), "amazon:B0C59BVJ3N")

        extracted_asin = normalize_external_product_id(
            "amazon",
            None,
            "https://www.amazon.com.br/Produto/dp/b09tmn58kl?tag=test",
        )
        self.assertEqual(extracted_asin, "B09TMN58KL")

        ali_id = normalize_external_product_id(
            "aliexpress",
            None,
            "https://pt.aliexpress.com/item/4000283772010.html",
        )
        self.assertEqual(ali_id, "4000283772010")
        self.assertEqual(build_product_id("aliexpress", ali_id, 2), "aliexpress:4000283772010")

        fallback_pid = build_product_id("amazon", None, 42)
        self.assertEqual(fallback_pid, "amazon:wishlist_42")


class TestGoldOpportunityRules(unittest.TestCase):
    def test_medallion_paths_match_gemini_architecture(self) -> None:
        paths = build_medallion_paths()
        self.assertEqual(paths["bronze_raw"], "s3a://bronze/raw")
        self.assertEqual(paths["silver_prices"], "s3a://silver/cleaned/prices")
        self.assertEqual(paths["gold_dim_products"], "s3a://gold/curated/dim_products")
        self.assertEqual(paths["gold_fact_price_history"], "s3a://gold/curated/fact_price_history")
        self.assertEqual(
            paths["gold_promo_opportunities"],
            "s3a://gold/curated/gold_promo_opportunities",
        )

    def test_opportunity_triggered_by_target_price(self) -> None:
        metrics = evaluate_promo_opportunity(
            current_price_brl=Decimal("250.00"),
            target_price_brl=Decimal("260.00"),
            avg_price_30d_brl=Decimal("270.00"),
            min_price_historical_brl=Decimal("240.00"),
            max_price_historical_brl=Decimal("300.00"),
        )
        self.assertTrue(metrics.is_below_target)
        self.assertFalse(metrics.is_15pct_below_avg_30d)
        self.assertTrue(metrics.is_promo_opportunity)
        self.assertEqual(metrics.discount_vs_target_pct, Decimal("3.85"))
        self.assertEqual(metrics.discount_vs_avg_30d_pct, Decimal("7.41"))

    def test_opportunity_triggered_by_15pct_below_30d_average(self) -> None:
        metrics = evaluate_promo_opportunity(
            current_price_brl=Decimal("850.00"),
            target_price_brl=Decimal("800.00"),
            avg_price_30d_brl=Decimal("1000.00"),
            min_price_historical_brl=Decimal("850.00"),
            max_price_historical_brl=Decimal("1100.00"),
        )
        self.assertFalse(metrics.is_below_target)
        self.assertTrue(metrics.is_15pct_below_avg_30d)
        self.assertTrue(metrics.is_promo_opportunity)
        self.assertEqual(metrics.discount_vs_avg_30d_pct, Decimal("15.00"))

    def test_not_opportunity_when_above_target_and_within_15pct_of_30d_avg(self) -> None:
        metrics = evaluate_promo_opportunity(
            current_price_brl=Decimal("900.00"),
            target_price_brl=Decimal("800.00"),
            avg_price_30d_brl=Decimal("1000.00"),
            min_price_historical_brl=Decimal("820.00"),
            max_price_historical_brl=Decimal("1050.00"),
        )
        self.assertFalse(metrics.is_below_target)
        self.assertFalse(metrics.is_15pct_below_avg_30d)
        self.assertFalse(metrics.is_promo_opportunity)
        self.assertEqual(metrics.discount_vs_avg_30d_pct, Decimal("10.00"))


if __name__ == "__main__":
    unittest.main()
