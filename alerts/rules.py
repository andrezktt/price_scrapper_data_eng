"""Pure business rules for Telegram promo alerts and 24-hour idempotency.

Rules enforced per GEMINI.md Section 5:
1. Trigger only if `current_price <= target_price` OR `current_price <= avg_price_30d * 0.85`
   (at least 15% below the 30-day rolling average).
2. Suppress if an alert (`sent` or `dry_run`) was already recorded for the same product
   in the same (or better) price band within the last 24 hours.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import html
from typing import Iterable

DISCOUNT_30D_MULTIPLIER = Decimal("0.85")
DEDUP_ACTIVE_STATUSES = frozenset({"sent", "dry_run"})


@dataclass(frozen=True)
class PromoOpportunity:
    product_id: str
    wishlist_id: int
    product_name: str
    source: str
    url: str
    active: bool
    current_price_brl: Decimal
    target_price_brl: Decimal
    avg_price_30d_brl: Decimal
    min_price_historical_brl: Decimal
    discount_vs_avg_30d_pct: Decimal
    discount_vs_target_pct: Decimal
    last_collected_at: datetime | None = None


@dataclass(frozen=True)
class AlertHistoryRecord:
    product_id: str
    alerted_price: Decimal
    sent_at: datetime
    status: str


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _quantize_money(value: Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def evaluate_alert_trigger(
    current_price_brl: Decimal,
    target_price_brl: Decimal,
    avg_price_30d_brl: Decimal,
) -> str | None:
    """Return trigger reason if alert conditions are met, else None."""
    current = _quantize_money(current_price_brl)
    target = _quantize_money(target_price_brl)
    avg_30d = _quantize_money(avg_price_30d_brl)

    if current <= Decimal("0") or target <= Decimal("0") or avg_30d <= Decimal("0"):
        return None

    below_target = current <= target
    threshold_30d = (avg_30d * DISCOUNT_30D_MULTIPLIER).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    below_30d_15pct = current <= threshold_30d

    if below_target and below_30d_15pct:
        return "both"
    if below_target:
        return "below_target"
    if below_30d_15pct:
        return "below_30d_avg_15pct"
    return None


def is_same_or_worse_price_band(
    current_price_brl: Decimal,
    previous_alerted_price_brl: Decimal,
    band_pct: Decimal = Decimal("2.0"),
) -> bool:
    """Return True if `current_price_brl` is in the same price band (or higher) as a prior alert.

    An alert is only re-enabled within the 24h window when the price drops strictly below
    `previous_alerted_price * (1 - band_pct / 100)`, avoiding duplicate notifications on minor
    fluctuations or price rebounds.
    """
    current = _quantize_money(current_price_brl)
    previous = _quantize_money(previous_alerted_price_brl)
    if previous <= Decimal("0"):
        return False

    tolerance = max(Decimal("0"), Decimal(str(band_pct)))
    lower_bound = (previous * (Decimal("100") - tolerance) / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return current >= lower_bound


def should_suppress_alert(
    product_id: str,
    current_price_brl: Decimal,
    recent_alerts: Iterable[AlertHistoryRecord],
    now: datetime | None = None,
    window_hours: int = 24,
    band_pct: Decimal = Decimal("2.0"),
) -> bool:
    """Return True when a recent successful/dry-run alert suppresses a duplicate send."""
    reference_now = _ensure_utc(now or datetime.now(timezone.utc))
    cutoff = reference_now - timedelta(hours=window_hours)

    for record in recent_alerts:
        if record.product_id != product_id:
            continue
        if record.status not in DEDUP_ACTIVE_STATUSES:
            continue
        if _ensure_utc(record.sent_at) < cutoff:
            continue
        if is_same_or_worse_price_band(
            current_price_brl=current_price_brl,
            previous_alerted_price_brl=record.alerted_price,
            band_pct=band_pct,
        ):
            return True
    return False


def format_brl(value: Decimal) -> str:
    """Format a Decimal monetary amount in Brazilian Real format (e.g. R$ 1.299,90)."""
    quantized = _quantize_money(value)
    us_formatted = f"{quantized:,.2f}"
    br_formatted = us_formatted.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"R$ {br_formatted}"


def format_telegram_message(opportunity: PromoOpportunity, trigger_reason: str) -> str:
    """Build an HTML-safe Telegram notification message in Portuguese."""
    reason_labels = {
        "both": "Abaixo do preço-alvo E ≥15% abaixo da média de 30 dias",
        "below_target": "Atingiu ou ficou abaixo do preço-alvo",
        "below_30d_avg_15pct": "Pelo menos 15% abaixo da média móvel de 30 dias",
    }
    reason_text = reason_labels.get(trigger_reason, trigger_reason)
    store_label = "Amazon" if opportunity.source == "amazon" else "AliExpress"
    safe_name = html.escape(opportunity.product_name)
    safe_url = html.escape(opportunity.url, quote=True)
    discount_str = f"{opportunity.discount_vs_avg_30d_pct:.2f}%"

    return (
        f"🔥 <b>Alerta de Promoção — {store_label}</b>\n\n"
        f"<b>Produto:</b> {safe_name}\n"
        f"<b>Motivo:</b> {html.escape(reason_text)}\n"
        f"<b>Preço atual:</b> {format_brl(opportunity.current_price_brl)}\n"
        f"<b>Preço-alvo:</b> {format_brl(opportunity.target_price_brl)}\n"
        f"<b>Média 30d:</b> {format_brl(opportunity.avg_price_30d_brl)} "
        f"(desconto: {discount_str})\n"
        f"<b>Menor histórico:</b> {format_brl(opportunity.min_price_historical_brl)}\n\n"
        f"🔗 <a href=\"{safe_url}\">Abrir oferta</a>"
    )
