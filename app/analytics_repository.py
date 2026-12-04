"""Read-only analytical repository querying PostgreSQL Gold & Alert tables for Streamlit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable

from app.db import get_connection


@dataclass(frozen=True)
class DashboardKPIs:
    total_wishlist: int
    active_wishlist: int
    tracked_products: int
    active_promos: int
    total_price_samples: int
    alerts_last_24h: int
    best_discount_pct: Decimal | None
    last_collection_at: datetime | None


@dataclass(frozen=True)
class GoldPromoRow:
    product_id: str
    wishlist_id: int
    product_name: str
    source: str
    external_product_id: str | None
    url: str
    active: bool
    current_price_brl: Decimal
    target_price_brl: Decimal
    avg_price_30d_brl: Decimal
    min_price_historical_brl: Decimal
    max_price_historical_brl: Decimal
    samples_30d: int
    discount_vs_avg_30d_pct: Decimal
    discount_vs_target_pct: Decimal
    is_below_target: bool
    is_15pct_below_avg_30d: bool
    is_promo_opportunity: bool
    last_collected_at: datetime | None
    updated_at: datetime | None


@dataclass(frozen=True)
class PriceHistoryPoint:
    event_id: str
    product_id: str
    product_name: str
    source: str
    price_brl: Decimal
    original_price: Decimal
    original_currency: str
    fx_rate_to_brl: Decimal
    availability_text: str | None
    scraper_mode: str | None
    collected_at: datetime


@dataclass(frozen=True)
class AlertLogRow:
    id: int
    product_id: str
    wishlist_id: int | None
    product_name: str
    source: str
    alerted_price: Decimal
    target_price: Decimal
    avg_price_30d: Decimal
    discount_vs_avg_30d_pct: Decimal
    trigger_reason: str
    message_text: str
    status: str
    telegram_message_id: str | None
    error_message: str | None
    sent_at: datetime


def format_currency(value: Decimal | float | None, currency: str = "BRL") -> str:
    """Format monetary value in BR notation (`R$ 1.299,90` or `US$ 72,85`)."""
    if value is None:
        return "-"
    symbol = "R$" if currency.upper() == "BRL" else "US$"
    formatted = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{symbol} {formatted}"


def format_brl(value: Decimal | float | None) -> str:
    """Shortcut for Brazilian Real formatting."""
    return format_currency(value, "BRL")


def format_pct(value: Decimal | float | None) -> str:
    """Format signed percentage string (e.g. `+18,50%` or `-4,20%`)."""
    if value is None:
        return "-"
    num = float(value)
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.2f}%".replace(".", ",")


def compute_alert_status_counts(rows: list[AlertLogRow]) -> dict[str, int]:
    """Aggregate counts by status for alert audit KPI cards."""
    counts = {"total": len(rows), "sent": 0, "dry_run": 0, "failed": 0}
    for row in rows:
        if row.status in counts:
            counts[row.status] += 1
    return counts


class AnalyticsRepository:
    """Analytical queries over `wishlist`, `dim_products`, `fact_price_history`, `gold_promo_opportunities`, and `alert_history`."""

    def __init__(self, conn_factory: Callable[[], Any] = get_connection) -> None:
        self._conn_factory = conn_factory

    def get_dashboard_kpis(self) -> DashboardKPIs:
        query = """
            SELECT
                (SELECT COUNT(*) FROM wishlist) AS total_wishlist,
                (SELECT COUNT(*) FROM wishlist WHERE active = TRUE) AS active_wishlist,
                (SELECT COUNT(*) FROM dim_products) AS tracked_products,
                (SELECT COUNT(*) FROM gold_promo_opportunities WHERE active = TRUE AND is_promo_opportunity = TRUE) AS active_promos,
                (SELECT COUNT(*) FROM fact_price_history) AS total_price_samples,
                (SELECT COUNT(*) FROM alert_history WHERE sent_at >= NOW() - INTERVAL '24 hours' AND status IN ('sent', 'dry_run')) AS alerts_last_24h,
                (SELECT MAX(discount_vs_avg_30d_pct) FROM gold_promo_opportunities WHERE active = TRUE) AS best_discount_pct,
                (SELECT MAX(collected_at) FROM fact_price_history) AS last_collection_at;
        """
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query)
                row = cur.fetchone()
        finally:
            conn.close()

        return DashboardKPIs(
            total_wishlist=int(row[0] or 0),
            active_wishlist=int(row[1] or 0),
            tracked_products=int(row[2] or 0),
            active_promos=int(row[3] or 0),
            total_price_samples=int(row[4] or 0),
            alerts_last_24h=int(row[5] or 0),
            best_discount_pct=Decimal(str(row[6])) if row[6] is not None else None,
            last_collection_at=row[7],
        )

    def list_promo_opportunities(
        self,
        source: str | None = None,
        only_promos: bool = False,
        only_active: bool = True,
        search: str | None = None,
    ) -> list[GoldPromoRow]:
        clauses: list[str] = []
        params: list[Any] = []

        if source:
            clauses.append("source = %s")
            params.append(source.strip().lower())
        if only_promos:
            clauses.append("is_promo_opportunity = TRUE")
        if only_active:
            clauses.append("active = TRUE")
        if search and search.strip():
            like_pattern = f"%{search.strip()}%"
            clauses.append("(product_name ILIKE %s OR product_id ILIKE %s OR COALESCE(external_product_id, '') ILIKE %s)")
            params.extend([like_pattern, like_pattern, like_pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT
                product_id, wishlist_id, product_name, source, external_product_id,
                url, active, current_price_brl, target_price_brl,
                avg_price_30d_brl, min_price_historical_brl, max_price_historical_brl,
                samples_30d, discount_vs_avg_30d_pct, discount_vs_target_pct,
                is_below_target, is_15pct_below_avg_30d, is_promo_opportunity,
                last_collected_at, updated_at
            FROM gold_promo_opportunities
            {where_sql}
            ORDER BY is_promo_opportunity DESC, discount_vs_avg_30d_pct DESC, product_name ASC;
        """

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            GoldPromoRow(
                product_id=row[0],
                wishlist_id=int(row[1]),
                product_name=row[2],
                source=row[3],
                external_product_id=row[4],
                url=row[5],
                active=bool(row[6]),
                current_price_brl=Decimal(str(row[7])),
                target_price_brl=Decimal(str(row[8])),
                avg_price_30d_brl=Decimal(str(row[9])),
                min_price_historical_brl=Decimal(str(row[10])),
                max_price_historical_brl=Decimal(str(row[11])),
                samples_30d=int(row[12]),
                discount_vs_avg_30d_pct=Decimal(str(row[13])),
                discount_vs_target_pct=Decimal(str(row[14])),
                is_below_target=bool(row[15]),
                is_15pct_below_avg_30d=bool(row[16]),
                is_promo_opportunity=bool(row[17]),
                last_collected_at=row[18],
                updated_at=row[19],
            )
            for row in rows
        ]

    def list_products_for_history(self) -> list[dict[str, Any]]:
        query = """
            SELECT
                d.product_id,
                d.product_name,
                d.source,
                d.target_price_brl,
                d.url,
                d.active,
                g.current_price_brl,
                g.avg_price_30d_brl,
                g.min_price_historical_brl,
                g.max_price_historical_brl,
                COUNT(f.event_id) AS sample_count
            FROM dim_products d
            LEFT JOIN gold_promo_opportunities g ON g.product_id = d.product_id
            LEFT JOIN fact_price_history f ON f.product_id = d.product_id
            GROUP BY
                d.product_id, d.product_name, d.source, d.target_price_brl,
                d.url, d.active, g.current_price_brl, g.avg_price_30d_brl,
                g.min_price_historical_brl, g.max_price_historical_brl
            ORDER BY sample_count DESC, d.product_name ASC;
        """
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            {
                "product_id": row[0],
                "product_name": row[1],
                "source": row[2],
                "target_price_brl": Decimal(str(row[3])),
                "url": row[4],
                "active": bool(row[5]),
                "current_price_brl": Decimal(str(row[6])) if row[6] is not None else None,
                "avg_price_30d_brl": Decimal(str(row[7])) if row[7] is not None else None,
                "min_price_historical_brl": Decimal(str(row[8])) if row[8] is not None else None,
                "max_price_historical_brl": Decimal(str(row[9])) if row[9] is not None else None,
                "sample_count": int(row[10] or 0),
            }
            for row in rows
        ]

    def get_price_history(
        self,
        product_id: str,
        days: int | None = None,
    ) -> list[PriceHistoryPoint]:
        clauses = ["f.product_id = %s"]
        params: list[Any] = [product_id]
        if days is not None and days > 0:
            clauses.append("f.collected_at >= NOW() - (%s * INTERVAL '1 day')")
            params.append(int(days))

        query = f"""
            SELECT
                f.event_id,
                f.product_id,
                COALESCE(d.product_name, f.product_id) AS product_name,
                f.source,
                f.price_brl,
                f.original_price,
                f.original_currency,
                f.fx_rate_to_brl,
                f.availability_text,
                f.scraper_mode,
                f.collected_at
            FROM fact_price_history f
            LEFT JOIN dim_products d ON d.product_id = f.product_id
            WHERE {' AND '.join(clauses)}
            ORDER BY f.collected_at ASC;
        """
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            PriceHistoryPoint(
                event_id=row[0],
                product_id=row[1],
                product_name=row[2],
                source=row[3],
                price_brl=Decimal(str(row[4])),
                original_price=Decimal(str(row[5])),
                original_currency=row[6],
                fx_rate_to_brl=Decimal(str(row[7])),
                availability_text=row[8],
                scraper_mode=row[9],
                collected_at=row[10],
            )
            for row in rows
        ]

    def list_alert_history(
        self,
        status: str | None = None,
        source: str | None = None,
        limit: int = 100,
    ) -> list[AlertLogRow]:
        clauses: list[str] = []
        params: list[Any] = []

        if status:
            clauses.append("status = %s")
            params.append(status.strip().lower())
        if source:
            clauses.append("source = %s")
            params.append(source.strip().lower())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 500)))

        query = f"""
            SELECT
                id, product_id, wishlist_id, product_name, source,
                alerted_price, target_price, avg_price_30d, discount_vs_avg_30d_pct,
                trigger_reason, message_text, status, telegram_message_id,
                error_message, sent_at
            FROM alert_history
            {where_sql}
            ORDER BY sent_at DESC
            LIMIT %s;
        """
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
        finally:
            conn.close()

        return [
            AlertLogRow(
                id=int(row[0]),
                product_id=row[1],
                wishlist_id=int(row[2]) if row[2] is not None else None,
                product_name=row[3],
                source=row[4],
                alerted_price=Decimal(str(row[5])),
                target_price=Decimal(str(row[6])),
                avg_price_30d=Decimal(str(row[7])),
                discount_vs_avg_30d_pct=Decimal(str(row[8])),
                trigger_reason=row[9],
                message_text=row[10],
                status=row[11],
                telegram_message_id=row[12],
                error_message=row[13],
                sent_at=row[14],
            )
            for row in rows
        ]
