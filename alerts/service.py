"""Alert dispatcher service reading `gold_promo_opportunities` and enforcing `alert_history` idempotency."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import logging
import os
from pathlib import Path
from typing import Any, Protocol

from alerts.rules import (
    AlertHistoryRecord,
    PromoOpportunity,
    evaluate_alert_trigger,
    format_telegram_message,
    should_suppress_alert,
)
from alerts.telegram_client import TelegramClient, TelegramSendResult

logger = logging.getLogger(__name__)


class AlertRepositoryProtocol(Protocol):
    def ensure_schema(self) -> None: ...
    def list_active_opportunities(self) -> list[PromoOpportunity]: ...
    def list_recent_alerts(self, window_hours: int) -> list[AlertHistoryRecord]: ...
    def record_alert(
        self,
        opportunity: PromoOpportunity,
        trigger_reason: str,
        message_text: str,
        result: TelegramSendResult,
        sent_at: datetime,
    ) -> None: ...


def get_pg_params() -> dict[str, Any]:
    return {
        "host": os.environ.get("POSTGRES_HOST", "postgres"),
        "port": int(os.environ.get("POSTGRES_PORT", "5432")),
        "user": os.environ.get("POSTGRES_USER", "price_admin"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev"),
        "dbname": os.environ.get("APP_DB_NAME", "price_monitor"),
    }


def _find_migration_file(filename: str) -> Path:
    candidates = [
        Path(os.environ.get("MIGRATIONS_DIR", "/opt/airflow/migrations")) / filename,
        Path("/opt/airflow/migrations") / filename,
        Path(__file__).resolve().parent.parent / "infra" / "postgres" / "migrations" / filename,
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(f"Migration file '{filename}' not found in {candidates}")


class PostgresAlertRepository:
    """PostgreSQL implementation for reading Gold promo opportunities and persisting `alert_history`."""

    def __init__(self, pg_params: dict[str, Any] | None = None) -> None:
        self.pg_params = pg_params or get_pg_params()

    def _connect(self):
        import psycopg2

        return psycopg2.connect(**self.pg_params)

    def ensure_schema(self) -> None:
        migration_file = _find_migration_file("003_create_alert_history.sql")
        sql = migration_file.read_text(encoding="utf-8")
        conn = self._connect()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(sql)
        finally:
            conn.close()

    def list_active_opportunities(self) -> list[PromoOpportunity]:
        query = """
            SELECT
                product_id,
                wishlist_id,
                product_name,
                source,
                url,
                active,
                current_price_brl,
                target_price_brl,
                avg_price_30d_brl,
                min_price_historical_brl,
                discount_vs_avg_30d_pct,
                discount_vs_target_pct,
                last_collected_at
            FROM gold_promo_opportunities
            WHERE active = TRUE
            ORDER BY product_id;
        """
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            PromoOpportunity(
                product_id=row[0],
                wishlist_id=int(row[1]),
                product_name=row[2],
                source=row[3],
                url=row[4],
                active=bool(row[5]),
                current_price_brl=Decimal(str(row[6])),
                target_price_brl=Decimal(str(row[7])),
                avg_price_30d_brl=Decimal(str(row[8])),
                min_price_historical_brl=Decimal(str(row[9])),
                discount_vs_avg_30d_pct=Decimal(str(row[10])),
                discount_vs_target_pct=Decimal(str(row[11])),
                last_collected_at=row[12],
            )
            for row in rows
        ]

    def list_recent_alerts(self, window_hours: int) -> list[AlertHistoryRecord]:
        query = """
            SELECT product_id, alerted_price, sent_at, status
            FROM alert_history
            WHERE sent_at >= NOW() - (%s * INTERVAL '1 hour')
              AND status IN ('sent', 'dry_run')
            ORDER BY sent_at DESC;
        """
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query, (int(window_hours),))
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            AlertHistoryRecord(
                product_id=row[0],
                alerted_price=Decimal(str(row[1])),
                sent_at=row[2],
                status=row[3],
            )
            for row in rows
        ]

    def record_alert(
        self,
        opportunity: PromoOpportunity,
        trigger_reason: str,
        message_text: str,
        result: TelegramSendResult,
        sent_at: datetime,
    ) -> None:
        query = """
            INSERT INTO alert_history (
                product_id,
                wishlist_id,
                product_name,
                source,
                alerted_price,
                target_price,
                avg_price_30d,
                discount_vs_avg_30d_pct,
                trigger_reason,
                message_text,
                status,
                telegram_message_id,
                error_message,
                sent_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """
        conn = self._connect()
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        query,
                        (
                            opportunity.product_id,
                            opportunity.wishlist_id,
                            opportunity.product_name,
                            opportunity.source,
                            opportunity.current_price_brl,
                            opportunity.target_price_brl,
                            opportunity.avg_price_30d_brl,
                            opportunity.discount_vs_avg_30d_pct,
                            trigger_reason,
                            message_text,
                            result.status,
                            result.telegram_message_id,
                            result.error_message,
                            sent_at,
                        ),
                    )
        finally:
            conn.close()


def dispatch_promo_alerts(
    repository: AlertRepositoryProtocol,
    telegram_client: TelegramClient,
    window_hours: int = 24,
    band_pct: Decimal = Decimal("2.0"),
    now: datetime | None = None,
) -> dict[str, int]:
    """Evaluate active Gold opportunities, enforce 24h idempotency, send and log alerts."""
    reference_now = now or datetime.now(timezone.utc)
    repository.ensure_schema()

    opportunities = repository.list_active_opportunities()
    recent_alerts = list(repository.list_recent_alerts(window_hours=window_hours))

    summary = {
        "evaluated": 0,
        "not_eligible": 0,
        "suppressed": 0,
        "sent": 0,
        "dry_run": 0,
        "failed": 0,
    }

    for opp in opportunities:
        summary["evaluated"] += 1
        trigger_reason = evaluate_alert_trigger(
            current_price_brl=opp.current_price_brl,
            target_price_brl=opp.target_price_brl,
            avg_price_30d_brl=opp.avg_price_30d_brl,
        )
        if trigger_reason is None:
            summary["not_eligible"] += 1
            logger.info(
                "[SKIP] product_id=%s current=%s target=%s avg30d=%s (criteria not met)",
                opp.product_id,
                opp.current_price_brl,
                opp.target_price_brl,
                opp.avg_price_30d_brl,
            )
            continue

        if should_suppress_alert(
            product_id=opp.product_id,
            current_price_brl=opp.current_price_brl,
            recent_alerts=recent_alerts,
            now=reference_now,
            window_hours=window_hours,
            band_pct=band_pct,
        ):
            summary["suppressed"] += 1
            logger.info(
                "[IDEMPOTENT-SKIP] product_id=%s price=%s already alerted within %sh price band",
                opp.product_id,
                opp.current_price_brl,
                window_hours,
            )
            continue

        message_text = format_telegram_message(opp, trigger_reason)
        send_result = telegram_client.send_message(message_text)
        repository.record_alert(
            opportunity=opp,
            trigger_reason=trigger_reason,
            message_text=message_text,
            result=send_result,
            sent_at=reference_now,
        )

        if send_result.status in ("sent", "dry_run"):
            summary[send_result.status] += 1
            recent_alerts.append(
                AlertHistoryRecord(
                    product_id=opp.product_id,
                    alerted_price=opp.current_price_brl,
                    sent_at=reference_now,
                    status=send_result.status,
                )
            )
            logger.info(
                "[ALERT:%s] product_id=%s price=%s reason=%s",
                send_result.status.upper(),
                opp.product_id,
                opp.current_price_brl,
                trigger_reason,
            )
        else:
            summary["failed"] += 1
            logger.error(
                "[ALERT:FAILED] product_id=%s error=%s",
                opp.product_id,
                send_result.error_message,
            )

    logger.info("Alert dispatch finished: %s", summary)
    return summary


def run_alert_dispatch() -> dict[str, int]:
    """Entry point configured from environment variables (used by CLI and Airflow DAG)."""
    window_hours = int(os.environ.get("ALERT_DEDUP_WINDOW_HOURS", "24"))
    band_pct = Decimal(os.environ.get("ALERT_PRICE_BAND_PCT", "2.0"))
    force_dry_run = os.environ.get("TELEGRAM_DRY_RUN", "false").strip().lower() in ("1", "true", "yes")

    repository = PostgresAlertRepository()
    client = TelegramClient(
        bot_token=os.environ.get("TELEGRAM_BOT_TOKEN"),
        chat_id=os.environ.get("TELEGRAM_CHAT_ID"),
        force_dry_run=force_dry_run,
    )
    return dispatch_promo_alerts(
        repository=repository,
        telegram_client=client,
        window_hours=window_hours,
        band_pct=band_pct,
    )
