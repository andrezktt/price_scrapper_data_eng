"""Unit tests for Wishlist URL, ID extraction, price, and currency validators."""

from __future__ import annotations

from decimal import Decimal
import unittest

from app.validators import (
    ValidationError,
    build_wishlist_input,
    parse_target_price,
    validate_and_normalize_url,
    validate_currency,
    validate_product_name,
)


class TestWishlistValidators(unittest.TestCase):
    def test_amazon_dp_url_canonicalizes_and_extracts_asin(self) -> None:
        raw = "https://www.amazon.com.br/Kindle-Paperwhite-16-GB/dp/b09tmn58kl?ref=sr_1_1&tag=promo-20#customerReviews"
        url, source, ext_id = validate_and_normalize_url(raw)
        self.assertEqual(source, "amazon")
        self.assertEqual(ext_id, "B09TMN58KL")
        self.assertEqual(url, "https://www.amazon.com.br/dp/B09TMN58KL")

    def test_amazon_gp_product_url_extracts_asin(self) -> None:
        raw = "http://amazon.com/gp/product/B08N5WRWNW?utm_source=test"
        url, source, ext_id = validate_and_normalize_url(raw)
        self.assertEqual(source, "amazon")
        self.assertEqual(ext_id, "B08N5WRWNW")
        self.assertEqual(url, "https://amazon.com/dp/B08N5WRWNW")

    def test_aliexpress_item_url_canonicalizes_and_extracts_item_id(self) -> None:
        raw = "https://pt.aliexpress.com/item/1005006123456789.html?spm=a2g0o.detail&utm_medium=social"
        url, source, ext_id = validate_and_normalize_url(raw)
        self.assertEqual(source, "aliexpress")
        self.assertEqual(ext_id, "1005006123456789")
        self.assertEqual(url, "https://pt.aliexpress.com/item/1005006123456789.html")

    def test_unsupported_store_raises_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            validate_and_normalize_url("https://www.mercadolivre.com.br/produto/123")

    def test_invalid_scheme_raises_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            validate_and_normalize_url("ftp://www.amazon.com.br/dp/B09TMN58KL")

    def test_parse_target_price_brazilian_and_us_formats(self) -> None:
        self.assertEqual(parse_target_price("R$ 1.299,90"), Decimal("1299.90"))
        self.assertEqual(parse_target_price("US$ 1,299.90"), Decimal("1299.90"))
        self.assertEqual(parse_target_price("450,5"), Decimal("450.50"))
        self.assertEqual(parse_target_price(299.9), Decimal("299.90"))
        self.assertEqual(parse_target_price(Decimal("99.995")), Decimal("100.00"))

    def test_parse_target_price_rejects_non_positive_and_invalid(self) -> None:
        for invalid in (0, -10, "0", "-5,00", "abc", True, ""):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValidationError):
                    parse_target_price(invalid)  # type: ignore[arg-type]

    def test_validate_currency(self) -> None:
        self.assertEqual(validate_currency("brl"), "BRL")
        self.assertEqual(validate_currency(" USD "), "USD")
        with self.assertRaises(ValidationError):
            validate_currency("EUR")

    def test_validate_product_name(self) -> None:
        self.assertEqual(validate_product_name("  Kindle   Paperwhite  "), "Kindle Paperwhite")
        with self.assertRaises(ValidationError):
            validate_product_name("   ")
        with self.assertRaises(ValidationError):
            validate_product_name("A" * 256)

    def test_build_wishlist_input_end_to_end(self) -> None:
        payload = build_wishlist_input(
            product_name="  SSD NVMe 1TB  ",
            url="https://www.amazon.com.br/Samsung-980/dp/B08V83JZH4?tag=abc",
            target_price="R$ 499,90",
            currency="brl",
            active=True,
        )
        self.assertEqual(payload.product_name, "SSD NVMe 1TB")
        self.assertEqual(payload.source, "amazon")
        self.assertEqual(payload.external_product_id, "B08V83JZH4")
        self.assertEqual(payload.url, "https://www.amazon.com.br/dp/B08V83JZH4")
        self.assertEqual(payload.target_price, Decimal("499.90"))
        self.assertEqual(payload.currency, "BRL")
        self.assertTrue(payload.active)


if __name__ == "__main__":
    unittest.main()
