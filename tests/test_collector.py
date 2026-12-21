"""Unit tests for collector HTML parsers, MockScraper, anti-bot delays, and Kafka publishing flow."""

from __future__ import annotations

from decimal import Decimal
import json
import random
import unittest

from app.wishlist_repository import WishlistItem
from collector.main import build_scraper, run_collection
from collector.models import RawPriceEvent
from collector.parsers import is_captcha_or_bot_wall, parse_product_html
from collector.scrapers import MockScraper, PlaywrightScraper, format_raw_price


class _FakeWishlistRepository:
    def __init__(self, items: list[WishlistItem]) -> None:
        self._items = items
        self.called_with_active_only: bool | None = None

    def list_items(self, active_only: bool | None = None) -> list[WishlistItem]:
        self.called_with_active_only = active_only
        if active_only is True:
            return [item for item in self._items if item.active]
        return list(self._items)


class _FakePublisher:
    def __init__(self) -> None:
        self.events: list[RawPriceEvent] = []
        self.flushed = False
        self.closed = False

    def publish(self, event: RawPriceEvent) -> None:
        self.events.append(event)

    def flush(self) -> None:
        self.flushed = True

    def close(self) -> None:
        self.closed = True


class TestCollectorParsers(unittest.TestCase):
    def test_parse_amazon_html_extracts_title_price_and_availability(self) -> None:
        html = """
        <html><body>
          <span id="productTitle">  Kindle Paperwhite 16GB  </span>
          <div id="corePriceDisplay_desktop_feature_div">
            <span class="a-offscreen">R$ 699,90</span>
          </div>
          <div id="availability"><span>Em estoque.</span></div>
        </body></html>
        """
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "ok")
        self.assertEqual(parsed.title, "Kindle Paperwhite 16GB")
        self.assertEqual(parsed.raw_price_text, "R$ 699,90")
        self.assertEqual(parsed.availability_text, "Em estoque.")

    def test_parse_amazon_whole_fraction_fallback(self) -> None:
        html = """
        <html><body>
          <span id="productTitle">Echo Dot 5</span>
          <span class="a-price-symbol">R$</span>
          <span class="a-price-whole">349,</span>
          <span class="a-price-fraction">90</span>
        </body></html>
        """
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "ok")
        self.assertEqual(parsed.raw_price_text, "R$ 349,90")

    def test_parse_amazon_ignores_strikethrough_basis_price_when_pricetopay_offscreen_is_empty(self) -> None:
        """Regression test for Amazon BR discounted book/agenda (e.g. Ano Todavia 2027: R$ 82,59 vs De: R$ 119,90)."""
        html = """
        <html><body>
          <span id="productTitle">Ano Todavia 2027: Especial 10 anos</span>
          <div class="a-carousel-container">
            <span class="a-price"><span class="a-offscreen">R$ 199,90</span></span>
          </div>
          <div id="installmentCalculator_feature_div">
            <span class="a-offscreen">R$ 91,60</span>
          </div>
          <div id="corePriceDisplay_desktop_feature_div">
            <span class="savingsPercentage">-31%</span>
            <span class="a-price aok-align-center reinventPricePriceToPayMargin priceToPay" data-a-size="xl">
              <span class="a-offscreen"> </span>
              <span aria-hidden="true">
                <span class="a-price-symbol">R$</span>
                <span class="a-price-whole">82<span class="a-price-decimal">,</span></span>
                <span class="a-price-fraction">59</span>
              </span>
            </span>
            <span class="basisPrice">
              De: <span class="a-price a-text-price" data-a-strike="true">
                <span class="a-offscreen">R$119,90</span>
              </span>
            </span>
          </div>
          <div id="availability"><span>Em estoque</span></div>
        </body></html>
        """
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "ok")
        self.assertEqual(parsed.raw_price_text, "R$ 82,59")

    def test_parse_amazon_ignores_earlier_strikethrough_and_reads_selected_book_swatch(self) -> None:
        html = """
        <html><body>
          <span id="productTitle">Livro Exemplo</span>
          <span class="a-price a-text-price" data-a-strike="true">
            <span class="a-offscreen">R$ 119,90</span>
          </span>
          <div id="tmmSwatches">
            <li class="swatchElement unselected">
              <span class="a-color-price">R$ 149,90</span>
            </li>
            <li class="swatchElement selected">
              <span class="a-color-price">R$ 82,59</span>
            </li>
          </div>
        </body></html>
        """
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "ok")
        self.assertEqual(parsed.raw_price_text, "R$ 82,59")

    def test_parse_amazon_never_returns_only_strikethrough_price(self) -> None:
        html = """
        <html><body>
          <span id="productTitle">Produto Indisponível</span>
          <span class="basisPrice">
            De: <span class="a-price a-text-price" data-a-strike="true">
              <span class="a-offscreen">R$ 119,90</span>
            </span>
          </span>
        </body></html>
        """
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "price_not_found")
        self.assertIsNone(parsed.raw_price_text)

    def test_parse_amazon_detects_captcha_without_bypass(self) -> None:
        html = """
        <html><head><title>Robot Check</title></head>
        <body><form action="/errors/validateCaptcha">Type the characters you see in this image</form></body>
        </html>
        """
        self.assertTrue(is_captcha_or_bot_wall(html))
        parsed = parse_product_html("amazon", html)
        self.assertEqual(parsed.scrape_status, "blocked_captcha")
        self.assertIsNone(parsed.raw_price_text)

    def test_parse_aliexpress_json_ld(self) -> None:
        html = """
        <html><head>
          <script type="application/ld+json">
            {"@type":"Product","name":"Anker Soundcore Q30","offers":{"price":"64.99","priceCurrency":"USD","availability":"InStock"}}
          </script>
        </head><body></body></html>
        """
        parsed = parse_product_html("aliexpress", html)
        self.assertEqual(parsed.scrape_status, "ok")
        self.assertEqual(parsed.title, "Anker Soundcore Q30")
        self.assertEqual(parsed.raw_price_text, "US$ 64.99")
        self.assertEqual(parsed.availability_text, "InStock")

    def test_parse_aliexpress_detects_punish_bot_wall(self) -> None:
        html = "<html><body><script>window.location='https://www.aliexpress.com/punish?x5secdata=123'</script></body></html>"
        parsed = parse_product_html("aliexpress", html)
        self.assertEqual(parsed.scrape_status, "blocked_captcha")
        self.assertIsNone(parsed.raw_price_text)


class TestCollectorFlow(unittest.TestCase):
    def _sample_items(self) -> list[WishlistItem]:
        return [
            WishlistItem(
                id=1,
                product_name="Kindle Paperwhite 16GB",
                source="amazon",
                external_product_id="B09TMN58KL",
                url="https://www.amazon.com.br/dp/B09TMN58KL",
                target_price=Decimal("1299.90"),
                currency="BRL",
                active=True,
            ),
            WishlistItem(
                id=2,
                product_name="Anker Soundcore Q30",
                source="aliexpress",
                external_product_id="1005006123456789",
                url="https://pt.aliexpress.com/item/1005006123456789.html",
                target_price=Decimal("89.99"),
                currency="USD",
                active=True,
            ),
            WishlistItem(
                id=3,
                product_name="Produto Pausado",
                source="amazon",
                external_product_id="B000000000",
                url="https://www.amazon.com.br/dp/B000000000",
                target_price=Decimal("100.00"),
                currency="BRL",
                active=False,
            ),
        ]

    def test_format_raw_price_brl_and_usd(self) -> None:
        self.assertEqual(format_raw_price(Decimal("1299.90"), "BRL"), "R$ 1.299,90")
        self.assertEqual(format_raw_price(Decimal("1299.90"), "USD"), "US$ 1,299.90")

    def test_run_collection_reads_only_active_items_and_publishes_to_kafka(self) -> None:
        repo = _FakeWishlistRepository(self._sample_items())
        scraper = MockScraper(rng=random.Random(42))
        publisher = _FakePublisher()

        summary = run_collection(
            repository=repo,  # type: ignore[arg-type]
            scraper=scraper,
            publisher=publisher,
        )

        self.assertTrue(repo.called_with_active_only)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["ok"], 2)
        self.assertTrue(publisher.flushed)
        self.assertTrue(publisher.closed)
        self.assertEqual(len(publisher.events), 2)

        amazon_evt, ali_evt = publisher.events
        self.assertEqual(amazon_evt.kafka_key, "amazon:B09TMN58KL")
        self.assertTrue(amazon_evt.raw_price_text and amazon_evt.raw_price_text.startswith("R$ "))
        self.assertEqual(ali_evt.kafka_key, "aliexpress:1005006123456789")
        self.assertTrue(ali_evt.raw_price_text and ali_evt.raw_price_text.startswith("US$ "))

        # Payload must serialize cleanly to valid JSON with partition columns
        parsed_json = json.loads(amazon_evt.to_json())
        self.assertEqual(parsed_json["source"], "amazon")
        self.assertRegex(parsed_json["dt"], r"^\d{4}-\d{2}-\d{2}$")

    def test_playwright_scraper_random_delay_within_bounds(self) -> None:
        recorded: list[float] = []
        scraper = PlaywrightScraper(
            min_delay_sec=2.0,
            max_delay_sec=5.0,
            rng=random.Random(7),
            sleep_fn=recorded.append,
        )
        delay = scraper._apply_random_delay()
        self.assertGreaterEqual(delay, 2.0)
        self.assertLessEqual(delay, 5.0)
        self.assertEqual(recorded, [delay])

    def test_build_scraper_rejects_unknown_mode(self) -> None:
        self.assertIsInstance(build_scraper("mock"), MockScraper)
        self.assertIsInstance(build_scraper("playwright"), PlaywrightScraper)
        with self.assertRaises(ValueError):
            build_scraper("invalid_mode")


if __name__ == "__main__":
    unittest.main()
