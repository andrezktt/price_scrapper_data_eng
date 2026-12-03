"""Pure HTML parsers for Amazon and AliExpress product pages plus bot-wall detection."""

from __future__ import annotations

from dataclasses import dataclass
import html as html_lib
import json
import re

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

_CAPTCHA_MARKERS = (
    "/errors/validatecaptcha",
    "type the characters you see in this image",
    "enter the characters you see below",
    "sorry, we just need to make sure you're not a robot",
    "robot check",
    "verify you are human",
    "cf-turnstile",
    "g-recaptcha",
    "hcaptcha",
    "x5secdata",
    "punish?x5secdata",
    "are you a robot",
)

_TITLE_TAG_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_OG_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)

# Amazon-specific patterns
_AMZ_PRODUCT_TITLE_RE = re.compile(
    r'id=["\']productTitle["\'][^>]*>(.*?)</span>', re.IGNORECASE | re.DOTALL
)
_AMZ_OFFSCREEN_PRICE_RE = re.compile(
    r'class=["\'][^"\']*\ba-offscreen\b[^"\']*["\'][^>]*>\s*([^<]*\d[^<]*)\s*<',
    re.IGNORECASE,
)
_AMZ_LEGACY_PRICE_RE = re.compile(
    r'id=["\'](?:priceblock_ourprice|priceblock_dealprice|price_inside_buybox)["\'][^>]*>(.*?)</span>',
    re.IGNORECASE | re.DOTALL,
)
_AMZ_WHOLE_FRAC_RE = re.compile(
    r'class=["\'][^"\']*\ba-price-symbol\b[^"\']*["\'][^>]*>(.*?)</span>.*?'
    r'class=["\'][^"\']*\ba-price-whole\b[^"\']*["\'][^>]*>(.*?)</span>.*?'
    r'class=["\'][^"\']*\ba-price-fraction\b[^"\']*["\'][^>]*>(.*?)</span>',
    re.IGNORECASE | re.DOTALL,
)
_AMZ_AVAILABILITY_RE = re.compile(
    r'id=["\']availability["\'][^>]*>(.*?)</div>', re.IGNORECASE | re.DOTALL
)

# AliExpress-specific patterns
_JSON_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_META_PRICE_AMOUNT_RE = re.compile(
    r'<meta[^>]+property=["\'](?:product:price:amount|og:price:amount)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_META_PRICE_CURRENCY_RE = re.compile(
    r'<meta[^>]+property=["\'](?:product:price:currency|og:price:currency)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_ALI_INLINE_PRICE_RE = re.compile(
    r"(?:R\$|US\$|\$)\s*\d[\d.,]*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedProduct:
    """Result of parsing a fetched product HTML document."""

    title: str | None
    raw_price_text: str | None
    availability_text: str | None
    scrape_status: str
    error_message: str | None = None


def _clean_text(raw: str | None) -> str | None:
    if not raw:
        return None
    stripped = _TAG_RE.sub(" ", raw)
    unescaped = html_lib.unescape(stripped)
    normalized = _WS_RE.sub(" ", unescaped).strip()
    return normalized or None


def is_captcha_or_bot_wall(html: str, title: str | None = None) -> bool:
    """Detect CAPTCHA or anti-bot interstitial pages without attempting any bypass."""
    haystack = f"{title or ''}\n{html}".lower()
    return any(marker in haystack for marker in _CAPTCHA_MARKERS)


def _extract_fallback_title(html: str) -> str | None:
    og = _OG_TITLE_RE.search(html)
    if og:
        return _clean_text(og.group(1))
    h1 = _H1_RE.search(html)
    if h1:
        return _clean_text(h1.group(1))
    tag = _TITLE_TAG_RE.search(html)
    if tag:
        return _clean_text(tag.group(1))
    return None


def parse_amazon_html(html: str) -> ParsedProduct:
    """Extract title, raw price string, and availability from an Amazon product page."""
    title_match = _AMZ_PRODUCT_TITLE_RE.search(html)
    title = _clean_text(title_match.group(1)) if title_match else _extract_fallback_title(html)

    if is_captcha_or_bot_wall(html, title):
        return ParsedProduct(
            title=title,
            raw_price_text=None,
            availability_text=None,
            scrape_status="blocked_captcha",
            error_message="Página de verificação anti-bot/CAPTCHA detectada na Amazon.",
        )

    raw_price: str | None = None
    offscreen = _AMZ_OFFSCREEN_PRICE_RE.search(html)
    if offscreen:
        raw_price = _clean_text(offscreen.group(1))
    else:
        legacy = _AMZ_LEGACY_PRICE_RE.search(html)
        if legacy:
            raw_price = _clean_text(legacy.group(1))
        else:
            parts = _AMZ_WHOLE_FRAC_RE.search(html)
            if parts:
                symbol = _clean_text(parts.group(1)) or ""
                whole = (_clean_text(parts.group(2)) or "").rstrip(",.")
                frac = _clean_text(parts.group(3)) or "00"
                sep = "," if "R$" in symbol else "."
                raw_price = f"{symbol} {whole}{sep}{frac}".strip()

    avail_match = _AMZ_AVAILABILITY_RE.search(html)
    availability = _clean_text(avail_match.group(1)) if avail_match else None

    if not raw_price:
        return ParsedProduct(
            title=title,
            raw_price_text=None,
            availability_text=availability,
            scrape_status="price_not_found",
            error_message="Preço não localizado no HTML retornado pela Amazon.",
        )

    return ParsedProduct(
        title=title,
        raw_price_text=raw_price,
        availability_text=availability,
        scrape_status="ok",
    )


def _extract_json_ld_price(html: str) -> tuple[str | None, str | None, str | None]:
    for match in _JSON_LD_RE.finditer(html):
        raw_json = match.group(1).strip()
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            continue

        candidates = data if isinstance(data, list) else [data]
        for node in candidates:
            if not isinstance(node, dict):
                continue
            offers = node.get("offers")
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict):
                price = offers.get("price") or offers.get("lowPrice")
                currency = offers.get("priceCurrency") or ""
                availability = offers.get("availability")
                name = node.get("name")
                if price is not None:
                    prefix = "R$" if str(currency).upper() == "BRL" else "US$" if str(currency).upper() == "USD" else str(currency)
                    formatted = f"{prefix} {price}".strip()
                    return (
                        _clean_text(str(name)) if name else None,
                        formatted,
                        _clean_text(str(availability)) if availability else None,
                    )
    return None, None, None


def parse_aliexpress_html(html: str) -> ParsedProduct:
    """Extract title, raw price string, and availability from an AliExpress product page."""
    ld_title, ld_price, ld_avail = _extract_json_ld_price(html)
    title = ld_title or _extract_fallback_title(html)

    if is_captcha_or_bot_wall(html, title):
        return ParsedProduct(
            title=title,
            raw_price_text=None,
            availability_text=None,
            scrape_status="blocked_captcha",
            error_message="Página de verificação anti-bot/CAPTCHA detectada no AliExpress.",
        )

    raw_price = ld_price
    if not raw_price:
        amount_match = _META_PRICE_AMOUNT_RE.search(html)
        if amount_match:
            amount = amount_match.group(1).strip()
            curr_match = _META_PRICE_CURRENCY_RE.search(html)
            curr = curr_match.group(1).strip().upper() if curr_match else ""
            prefix = "R$" if curr == "BRL" else "US$" if curr == "USD" else curr
            raw_price = f"{prefix} {amount}".strip()

    if not raw_price:
        inline = _ALI_INLINE_PRICE_RE.search(html)
        if inline:
            raw_price = _clean_text(inline.group(0))

    if not raw_price:
        return ParsedProduct(
            title=title,
            raw_price_text=None,
            availability_text=ld_avail,
            scrape_status="price_not_found",
            error_message="Preço não localizado no HTML retornado pelo AliExpress.",
        )

    return ParsedProduct(
        title=title,
        raw_price_text=raw_price,
        availability_text=ld_avail,
        scrape_status="ok",
    )


def parse_product_html(source: str, html: str) -> ParsedProduct:
    """Dispatch HTML parsing based on store source."""
    normalized = source.lower().strip()
    if normalized == "amazon":
        return parse_amazon_html(html)
    if normalized == "aliexpress":
        return parse_aliexpress_html(html)
    return ParsedProduct(
        title=None,
        raw_price_text=None,
        availability_text=None,
        scrape_status="error",
        error_message=f"Loja não suportada pelo parser: {source}",
    )
