"""Pure-Python transformation helpers & shared Medallion contracts for Silver and Gold jobs.

These functions define the exact business rules mirrored in Spark SQL expressions inside
`bronze_to_silver.py` and `silver_to_gold.py`, allowing fast, JVM-free unit testing.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

SILVER_TABLE_SUBPATH = "cleaned/prices"
GOLD_DIM_PRODUCTS_SUBPATH = "curated/dim_products"
GOLD_FACT_PRICE_HISTORY_SUBPATH = "curated/fact_price_history"
GOLD_PROMO_OPPORTUNITIES_SUBPATH = "curated/gold_promo_opportunities"

_AMAZON_ASIN_RE = re.compile(
    r"/(?:dp|gp/product|gp/aw/d|exec/obidos/ASIN)/([A-Z0-9]{10})(?:[/?#]|$)",
    re.IGNORECASE,
)
_ALIEXPRESS_ITEM_RE = re.compile(r"/(?:item|i)/(\d+)\.html(?:[/?#]|$)", re.IGNORECASE)
_NON_NUMERIC_RE = re.compile(r"[^0-9.,]")


def build_medallion_paths(
    *,
    bronze_bucket: str = "bronze",
    silver_bucket: str = "silver",
    gold_bucket: str = "gold",
) -> dict[str, str]:
    """Return canonical S3A paths across Bronze, Silver, and Gold Delta tables."""
    return {
        "bronze_raw": f"s3a://{bronze_bucket.strip('/')}/raw",
        "silver_prices": f"s3a://{silver_bucket.strip('/')}/{SILVER_TABLE_SUBPATH}",
        "gold_dim_products": f"s3a://{gold_bucket.strip('/')}/{GOLD_DIM_PRODUCTS_SUBPATH}",
        "gold_fact_price_history": f"s3a://{gold_bucket.strip('/')}/{GOLD_FACT_PRICE_HISTORY_SUBPATH}",
        "gold_promo_opportunities": f"s3a://{gold_bucket.strip('/')}/{GOLD_PROMO_OPPORTUNITIES_SUBPATH}",
    }


def detect_currency(raw_price_text: str | None, currency_hint: str | None = None) -> str:
    """Detect ISO currency (`BRL` or `USD`) from raw scraped monetary string with hint fallback."""
    text = (raw_price_text or "").upper()
    if "R$" in text or "BRL" in text:
        return "BRL"
    if "US$" in text or "USD" in text or "$" in text:
        return "USD"
    hint = (currency_hint or "").strip().upper()
    return hint if hint in ("BRL", "USD") else "BRL"


def clean_monetary_string(raw_price_text: str | None, currency: str = "BRL") -> Decimal | None:
    """Clean raw monetary string (e.g. `'R$ 1.299,90'`, `'R$269,87'`, `'US$ 1,299.90'`) into Decimal(12,2)."""
    if not raw_price_text or not isinstance(raw_price_text, str):
        return None
    if "-" in raw_price_text:
        return None

    cleaned = _NON_NUMERIC_RE.sub("", raw_price_text.strip())
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            normalized = cleaned.replace(".", "").replace(",", ".")
        else:
            normalized = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.search(r",\d{1,2}$", cleaned):
            normalized = cleaned.replace(",", ".")
        else:
            normalized = cleaned.replace(",", "")
    elif "." in cleaned:
        if currency.upper() == "BRL" and re.search(r"\.\d{3}$", cleaned):
            normalized = cleaned.replace(".", "")
        else:
            normalized = cleaned
    else:
        normalized = cleaned

    try:
        value = Decimal(normalized)
    except InvalidOperation:
        return None

    if value.is_nan() or value.is_infinite() or value <= 0:
        return None

    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def convert_to_brl(
    amount: Decimal,
    currency: str,
    usd_to_brl_rate: Decimal,
) -> tuple[Decimal, Decimal]:
    """Convert amount to BRL and return `(price_brl, fx_rate_applied)`."""
    curr = currency.strip().upper()
    if curr == "USD":
        rate = usd_to_brl_rate.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    else:
        rate = Decimal("1.0000")
    price_brl = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return price_brl, rate


def normalize_external_product_id(
    source: str,
    external_product_id: str | None,
    url: str | None,
) -> str | None:
    """Normalize store product identifier (Amazon ASIN uppercase / AliExpress numeric Item ID)."""
    src = (source or "").strip().lower()
    raw_id = (external_product_id or "").strip()

    if raw_id:
        return raw_id.upper() if src == "amazon" else raw_id

    if not url:
        return None

    if src == "amazon":
        match = _AMAZON_ASIN_RE.search(url)
        return match.group(1).upper() if match else None
    if src == "aliexpress":
        match = _ALIEXPRESS_ITEM_RE.search(url)
        return match.group(1) if match else None
    return None


def build_product_id(
    source: str,
    external_product_id: str | None,
    wishlist_id: int,
) -> str:
    """Build deterministic product_id (`{source}:{external_id}` or `{source}:wishlist_{id}`)."""
    src = (source or "unknown").strip().lower()
    ext = (external_product_id or "").strip()
    if ext:
        return f"{src}:{ext}"
    return f"{src}:wishlist_{wishlist_id}"


@dataclass(frozen=True)
class PromoOpportunityMetrics:
    """Calculated Gold opportunity metrics aligned with GEMINI.md Section 4 and 5."""

    current_price_brl: Decimal
    target_price_brl: Decimal
    avg_price_30d_brl: Decimal
    min_price_historical_brl: Decimal
    max_price_historical_brl: Decimal
    discount_vs_avg_30d_pct: Decimal
    discount_vs_target_pct: Decimal
    is_below_target: bool
    is_15pct_below_avg_30d: bool
    is_promo_opportunity: bool


def evaluate_promo_opportunity(
    *,
    current_price_brl: Decimal,
    target_price_brl: Decimal,
    avg_price_30d_brl: Decimal,
    min_price_historical_brl: Decimal,
    max_price_historical_brl: Decimal,
) -> PromoOpportunityMetrics:
    """Compute Gold discount percentages and alert eligibility flags."""
    q2 = Decimal("0.01")
    curr = current_price_brl.quantize(q2, rounding=ROUND_HALF_UP)
    target = target_price_brl.quantize(q2, rounding=ROUND_HALF_UP)
    avg30 = avg_price_30d_brl.quantize(q2, rounding=ROUND_HALF_UP)
    min_hist = min_price_historical_brl.quantize(q2, rounding=ROUND_HALF_UP)
    max_hist = max_price_historical_brl.quantize(q2, rounding=ROUND_HALF_UP)

    discount_vs_avg = (((avg30 - curr) / avg30) * Decimal("100")).quantize(q2, rounding=ROUND_HALF_UP)
    discount_vs_target = (((target - curr) / target) * Decimal("100")).quantize(q2, rounding=ROUND_HALF_UP)

    threshold_15pct = (avg30 * Decimal("0.85")).quantize(q2, rounding=ROUND_HALF_UP)
    is_below_target = curr <= target
    is_15pct_below_avg_30d = curr <= threshold_15pct

    return PromoOpportunityMetrics(
        current_price_brl=curr,
        target_price_brl=target,
        avg_price_30d_brl=avg30,
        min_price_historical_brl=min_hist,
        max_price_historical_brl=max_hist,
        discount_vs_avg_30d_pct=discount_vs_avg,
        discount_vs_target_pct=discount_vs_target,
        is_below_target=is_below_target,
        is_15pct_below_avg_30d=is_15pct_below_avg_30d,
        is_promo_opportunity=(is_below_target or is_15pct_below_avg_30d),
    )
