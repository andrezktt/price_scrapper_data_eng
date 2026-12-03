"""Scrapers (Mock and Playwright) collecting prices exclusively from active Wishlist URLs."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import logging
import random
import time
from typing import Callable, Protocol

from app.wishlist_repository import WishlistItem
from collector.models import RawPriceEvent
from collector.parsers import parse_product_html

logger = logging.getLogger(__name__)

REALISTIC_USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
)


class PriceScraper(Protocol):
    """Protocol implemented by both MockScraper and PlaywrightScraper."""

    def scrape_items(self, items: list[WishlistItem]) -> list[RawPriceEvent]:
        ...


def format_raw_price(amount: Decimal, currency: str) -> str:
    """Format decimal amount as realistic store raw text (`R$ 1.299,90` or `US$ 1,299.90`)."""
    quantized = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    us_formatted = f"{quantized:,.2f}"
    if currency.upper() == "BRL":
        br_formatted = us_formatted.replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {br_formatted}"
    return f"US$ {us_formatted}"


class MockScraper:
    """Deterministic-friendly mock scraper generating realistic raw store strings."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()

    def scrape_items(self, items: list[WishlistItem]) -> list[RawPriceEvent]:
        events: list[RawPriceEvent] = []
        for item in items:
            factor = Decimal(str(round(self._rng.uniform(0.80, 1.18), 4)))
            simulated_price = max(Decimal("1.00"), item.target_price * factor)
            raw_price_text = format_raw_price(simulated_price, item.currency)

            event = RawPriceEvent.create(
                wishlist_id=item.id,
                source=item.source,
                external_product_id=item.external_product_id,
                url=item.url,
                wishlist_product_name=item.product_name,
                scraped_title=f"{item.product_name} ({item.source.capitalize()})",
                raw_price_text=raw_price_text,
                currency_hint=item.currency,
                availability_text="Em estoque",
                scrape_status="ok",
                scraper_mode="mock",
                http_status=200,
            )
            events.append(event)
            logger.info(
                "[mock] wishlist_id=%s source=%s price=%s",
                item.id,
                item.source,
                raw_price_text,
            )
        return events


class PlaywrightScraper:
    """Headless Chromium scraper with randomized anti-bot delays and realistic headers."""

    def __init__(
        self,
        *,
        min_delay_sec: float = 3.0,
        max_delay_sec: float = 8.0,
        timeout_ms: int = 30000,
        rng: random.Random | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_delay_sec < 0 or max_delay_sec < min_delay_sec:
            raise ValueError("Intervalo de delay inválido para o PlaywrightScraper.")
        self.min_delay_sec = min_delay_sec
        self.max_delay_sec = max_delay_sec
        self.timeout_ms = timeout_ms
        self._rng = rng or random.Random()
        self._sleep = sleep_fn

    def _apply_random_delay(self) -> float:
        delay = self._rng.uniform(self.min_delay_sec, self.max_delay_sec)
        if delay > 0:
            logger.info("Aguardando %.2fs antes da próxima requisição (anti-bot)...", delay)
            self._sleep(delay)
        return delay

    def scrape_items(self, items: list[WishlistItem]) -> list[RawPriceEvent]:
        if not items:
            return []

        from playwright.sync_api import sync_playwright

        events: list[RawPriceEvent] = []
        user_agent = self._rng.choice(REALISTIC_USER_AGENTS)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=user_agent,
                locale="pt-BR",
                viewport={"width": 1366, "height": 768},
                extra_http_headers={
                    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
                },
            )
            try:
                for idx, item in enumerate(items):
                    if idx > 0:
                        self._apply_random_delay()

                    page = context.new_page()
                    try:
                        response = page.goto(
                            item.url,
                            wait_until="domcontentloaded",
                            timeout=self.timeout_ms,
                        )
                        http_status = response.status if response else None
                        # Short pause to allow dynamic price elements to settle
                        page.wait_for_timeout(1500)
                        html = page.content()

                        if http_status and http_status >= 400:
                            event = RawPriceEvent.create(
                                wishlist_id=item.id,
                                source=item.source,
                                external_product_id=item.external_product_id,
                                url=item.url,
                                wishlist_product_name=item.product_name,
                                currency_hint=item.currency,
                                scraper_mode="playwright",
                                scrape_status="http_error",
                                error_message=f"HTTP {http_status} ao acessar {item.url}",
                                http_status=http_status,
                            )
                        else:
                            parsed = parse_product_html(item.source, html)
                            event = RawPriceEvent.create(
                                wishlist_id=item.id,
                                source=item.source,
                                external_product_id=item.external_product_id,
                                url=item.url,
                                wishlist_product_name=item.product_name,
                                scraped_title=parsed.title,
                                raw_price_text=parsed.raw_price_text,
                                currency_hint=item.currency,
                                availability_text=parsed.availability_text,
                                scrape_status=parsed.scrape_status,
                                error_message=parsed.error_message,
                                scraper_mode="playwright",
                                http_status=http_status,
                            )
                    except Exception as exc:
                        logger.warning(
                            "[playwright] Erro ao coletar wishlist_id=%s (%s): %s",
                            item.id,
                            item.url,
                            exc,
                        )
                        event = RawPriceEvent.create(
                            wishlist_id=item.id,
                            source=item.source,
                            external_product_id=item.external_product_id,
                            url=item.url,
                            wishlist_product_name=item.product_name,
                            currency_hint=item.currency,
                            scraper_mode="playwright",
                            scrape_status="error",
                            error_message=str(exc),
                        )
                    finally:
                        page.close()

                    events.append(event)
                    logger.info(
                        "[playwright] wishlist_id=%s source=%s status=%s price=%s",
                        item.id,
                        item.source,
                        event.scrape_status,
                        event.raw_price_text,
                    )
            finally:
                context.close()
                browser.close()

        return events
