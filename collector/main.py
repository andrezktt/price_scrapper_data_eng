"""CLI entrypoint for collecting prices of active Wishlist items and publishing to Kafka."""

from __future__ import annotations

from collections import Counter
import logging
import os
import sys

from app.db import run_migrations
from app.wishlist_repository import WishlistRepository
from collector.producer import EventPublisher, KafkaEventProducer
from collector.scrapers import MockScraper, PlaywrightScraper, PriceScraper

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("collector.main")


def build_scraper(mode: str | None = None) -> PriceScraper:
    selected = (mode or os.environ.get("SCRAPER_MODE", "mock")).strip().lower()
    if selected == "mock":
        return MockScraper()
    if selected == "playwright":
        min_delay = float(os.environ.get("SCRAPER_MIN_DELAY_SEC", "3.0"))
        max_delay = float(os.environ.get("SCRAPER_MAX_DELAY_SEC", "8.0"))
        timeout_ms = int(os.environ.get("SCRAPER_TIMEOUT_MS", "30000"))
        return PlaywrightScraper(
            min_delay_sec=min_delay,
            max_delay_sec=max_delay,
            timeout_ms=timeout_ms,
        )
    raise ValueError(f"SCRAPER_MODE inválido: '{selected}'. Use 'mock' ou 'playwright'.")


def run_collection(
    *,
    repository: WishlistRepository,
    scraper: PriceScraper,
    publisher: EventPublisher,
) -> dict[str, int]:
    """Read ONLY active wishlist items, scrape prices, and publish raw events to Kafka."""
    active_items = repository.list_items(active_only=True)
    if not active_items:
        logger.info("Nenhum item ativo encontrado na tabela wishlist. Encerrando coleta.")
        return {"total": 0}

    logger.info("Iniciando coleta de %d item(ns) ativo(s) da wishlist...", len(active_items))
    events = scraper.scrape_items(active_items)

    status_counts: Counter[str] = Counter()
    try:
        for event in events:
            publisher.publish(event)
            status_counts[event.scrape_status] += 1
        publisher.flush()
    finally:
        publisher.close()

    summary = {"total": len(events), **dict(status_counts)}
    logger.info("Coleta finalizada: %s", summary)
    return summary


def main() -> int:
    run_migrations()
    bootstrap_servers = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    topic = os.environ.get("KAFKA_RAW_TOPIC", "ecommerce.prices.raw")

    repository = WishlistRepository()
    scraper = build_scraper()
    publisher = KafkaEventProducer(bootstrap_servers=bootstrap_servers, topic=topic)

    summary = run_collection(repository=repository, scraper=scraper, publisher=publisher)
    print(f"=== COLLECTOR FINISHED: {summary} ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
