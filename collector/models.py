"""Event contract for raw price observations published to Kafka (`ecommerce.prices.raw`)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import uuid


@dataclass(frozen=True)
class RawPriceEvent:
    """Raw price scraping event preserving original scraped strings for Bronze storage."""

    event_id: str
    wishlist_id: int
    source: str
    external_product_id: str | None
    url: str
    wishlist_product_name: str
    scraped_title: str | None
    raw_price_text: str | None
    currency_hint: str
    availability_text: str | None
    scrape_status: str
    error_message: str | None
    scraper_mode: str
    http_status: int | None
    collected_at: str
    dt: str

    @property
    def kafka_key(self) -> str:
        """Partition key ensuring per-product ordering inside Kafka."""
        identifier = self.external_product_id or str(self.wishlist_id)
        return f"{self.source}:{identifier}"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def create(
        cls,
        *,
        wishlist_id: int,
        source: str,
        external_product_id: str | None,
        url: str,
        wishlist_product_name: str,
        currency_hint: str,
        scraper_mode: str,
        scrape_status: str,
        scraped_title: str | None = None,
        raw_price_text: str | None = None,
        availability_text: str | None = None,
        error_message: str | None = None,
        http_status: int | None = None,
        collected_at: datetime | None = None,
    ) -> "RawPriceEvent":
        ts = collected_at or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_utc = ts.astimezone(timezone.utc)
        return cls(
            event_id=str(uuid.uuid4()),
            wishlist_id=wishlist_id,
            source=source.lower(),
            external_product_id=external_product_id,
            url=url,
            wishlist_product_name=wishlist_product_name,
            scraped_title=scraped_title,
            raw_price_text=raw_price_text,
            currency_hint=currency_hint.upper(),
            availability_text=availability_text,
            scrape_status=scrape_status,
            error_message=error_message,
            scraper_mode=scraper_mode,
            http_status=http_status,
            collected_at=ts_utc.isoformat(),
            dt=ts_utc.strftime("%Y-%m-%d"),
        )
