"""Kafka producer publishing raw price events to `ecommerce.prices.raw`."""

from __future__ import annotations

import logging
from typing import Protocol

from collector.models import RawPriceEvent

logger = logging.getLogger(__name__)


class EventPublisher(Protocol):
    """Protocol for publishing raw price events (facilitates unit testing)."""

    def publish(self, event: RawPriceEvent) -> None:
        ...

    def flush(self) -> None:
        ...

    def close(self) -> None:
        ...


class KafkaEventProducer:
    """Thin wrapper over `kafka-python-ng` KafkaProducer with reliable delivery (`acks=all`)."""

    def __init__(self, bootstrap_servers: str, topic: str) -> None:
        from kafka import KafkaProducer

        self._topic = topic
        self._producer = KafkaProducer(
            bootstrap_servers=[s.strip() for s in bootstrap_servers.split(",") if s.strip()],
            acks="all",
            retries=3,
            key_serializer=lambda k: k.encode("utf-8"),
            value_serializer=lambda v: v.encode("utf-8"),
        )

    def publish(self, event: RawPriceEvent) -> None:
        future = self._producer.send(
            self._topic,
            key=event.kafka_key,
            value=event.to_json(),
        )
        metadata = future.get(timeout=15)
        logger.info(
            "Publicado no Kafka topic=%s partition=%s offset=%s key=%s",
            metadata.topic,
            metadata.partition,
            metadata.offset,
            event.kafka_key,
        )

    def flush(self) -> None:
        self._producer.flush(timeout=15)

    def close(self) -> None:
        self._producer.close(timeout=15)
