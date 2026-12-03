"""Validation and normalization helpers for Wishlist product entries."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

SUPPORTED_SOURCES = ("amazon", "aliexpress")
SUPPORTED_CURRENCIES = ("BRL", "USD")

_MAX_TARGET_PRICE = Decimal("9999999999.99")
_AMAZON_ASIN_RE = re.compile(
    r"/(?:dp|gp/product|gp/aw/d|exec/obidos/ASIN)/([A-Z0-9]{10})(?:[/?#]|$)",
    re.IGNORECASE,
)
_ALIEXPRESS_ITEM_RE = re.compile(r"/(?:item|i)/(\d+)\.html(?:[/?#]|$)", re.IGNORECASE)
_TRACKING_PARAM_PREFIXES = ("utm_", "pd_rd_", "pf_rd_", "spm", "aff_", "algo_")
_TRACKING_PARAM_EXACT = frozenset({"ref", "ref_", "tag", "qid", "sr", "keywords", "th", "psc"})


class ValidationError(ValueError):
    """Raised when a wishlist input field fails domain validation."""


@dataclass(frozen=True)
class WishlistInput:
    """Validated and normalized payload ready to persist into `wishlist`."""

    product_name: str
    source: str
    external_product_id: str | None
    url: str
    target_price: Decimal
    currency: str = "BRL"
    active: bool = True


def detect_source_from_host(hostname: str) -> str:
    """Detect supported store (`amazon` or `aliexpress`) from URL hostname."""
    host = hostname.lower().strip(".")
    if not host:
        raise ValidationError("URL inválida: domínio ausente.")

    labels = host.split(".")
    if "amazon" in labels:
        return "amazon"
    if "aliexpress" in labels:
        return "aliexpress"

    raise ValidationError(
        "Loja não suportada. Informe uma URL válida da Amazon ou do AliExpress."
    )


def extract_external_product_id(source: str, path: str) -> str | None:
    """Extract normalized product identifier (Amazon ASIN or AliExpress Item ID) from URL path."""
    if source == "amazon":
        match = _AMAZON_ASIN_RE.search(path)
        if match:
            return match.group(1).upper()
    elif source == "aliexpress":
        match = _ALIEXPRESS_ITEM_RE.search(path)
        if match:
            return match.group(1)
    return None


def validate_and_normalize_url(raw_url: str) -> tuple[str, str, str | None]:
    """Validate product URL, detect store source, extract external ID, and normalize tracking params."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValidationError("A URL do produto é obrigatória.")

    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme.lower() not in ("http", "https"):
        raise ValidationError("A URL deve começar com http:// ou https://.")
    if not parsed.netloc or not parsed.hostname:
        raise ValidationError("URL inválida: informe um domínio completo.")

    source = detect_source_from_host(parsed.hostname)
    external_id = extract_external_product_id(source, parsed.path or "")
    host = parsed.hostname.lower()
    if parsed.port:
        host = f"{host}:{parsed.port}"

    if source == "amazon" and external_id:
        normalized_url = f"https://{host}/dp/{external_id}"
    elif source == "aliexpress" and external_id:
        normalized_url = f"https://{host}/item/{external_id}.html"
    else:
        filtered_query = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAM_EXACT
            and not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        ]
        normalized_url = urlunparse(
            (
                "https",
                host,
                parsed.path or "/",
                "",
                urlencode(filtered_query),
                "",
            )
        )

    return normalized_url, source, external_id


def validate_product_name(name: str) -> str:
    """Validate and sanitize product display name."""
    if not isinstance(name, str):
        raise ValidationError("Nome do produto inválido.")
    cleaned = " ".join(name.strip().split())
    if not cleaned:
        raise ValidationError("O nome do produto é obrigatório.")
    if len(cleaned) > 255:
        raise ValidationError("O nome do produto deve ter no máximo 255 caracteres.")
    return cleaned


def parse_target_price(value: Decimal | int | float | str) -> Decimal:
    """Parse and validate target price (supports Brazilian and US numeric formats)."""
    if isinstance(value, bool):
        raise ValidationError("Preço-alvo inválido.")

    if isinstance(value, Decimal):
        dec_val = value
    elif isinstance(value, (int, float)):
        try:
            dec_val = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValidationError("Preço-alvo numérico inválido.") from exc
    elif isinstance(value, str):
        raw = value.strip()
        raw = re.sub(r"^(?:R\$|US\$|\$)\s*", "", raw, flags=re.IGNORECASE)
        raw = raw.replace(" ", "")
        if not raw:
            raise ValidationError("O preço-alvo é obrigatório.")
        # Handle Brazilian format ("1.299,90" or "299,90") vs US format ("1,299.90" or "299.90")
        if "," in raw and "." in raw:
            if raw.rfind(",") > raw.rfind("."):
                raw = raw.replace(".", "").replace(",", ".")
            else:
                raw = raw.replace(",", "")
        elif "," in raw:
            raw = raw.replace(",", ".")
        try:
            dec_val = Decimal(raw)
        except InvalidOperation as exc:
            raise ValidationError(f"Preço-alvo inválido: '{value}'.") from exc
    else:
        raise ValidationError("Tipo de preço-alvo inválido.")

    if dec_val.is_nan() or dec_val.is_infinite() or dec_val <= 0:
        raise ValidationError("O preço-alvo deve ser maior que zero.")
    if dec_val > _MAX_TARGET_PRICE:
        raise ValidationError("Preço-alvo excede o limite suportado.")

    return dec_val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_currency(currency: str) -> str:
    """Validate ISO currency code supported by the pipeline."""
    if not isinstance(currency, str):
        raise ValidationError("Moeda inválida.")
    code = currency.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise ValidationError(
            f"Moeda '{currency}' não suportada. Utilize uma de: {', '.join(SUPPORTED_CURRENCIES)}."
        )
    return code


def build_wishlist_input(
    product_name: str,
    url: str,
    target_price: Decimal | int | float | str,
    currency: str = "BRL",
    active: bool = True,
) -> WishlistInput:
    """Validate all fields and build a normalized `WishlistInput` object."""
    clean_name = validate_product_name(product_name)
    normalized_url, source, external_id = validate_and_normalize_url(url)
    clean_price = parse_target_price(target_price)
    clean_currency = validate_currency(currency)
    return WishlistInput(
        product_name=clean_name,
        source=source,
        external_product_id=external_id,
        url=normalized_url,
        target_price=clean_price,
        currency=clean_currency,
        active=bool(active),
    )
