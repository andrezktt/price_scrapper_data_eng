"""DOM-aware HTML parsers for Amazon and AliExpress product pages plus bot-wall detection."""

from __future__ import annotations

from dataclasses import dataclass
import html as html_lib
from html.parser import HTMLParser
import json
import re

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)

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
_PRICE_VALUE_RE = re.compile(r"(?:R\$|US\$|\$)?\s*\d[\d.,]*", re.IGNORECASE)

# Amazon-specific fallback patterns
_AMZ_PRODUCT_TITLE_RE = re.compile(
    r'id=["\']productTitle["\'][^>]*>(.*?)</span>', re.IGNORECASE | re.DOTALL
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

_AMZ_IGNORED_CLASSES = frozenset(
    {
        "a-text-price",
        "basisprice",
        "priceblockstrikepricestring",
        "a-text-strike",
        "savingspercentage",
        "a-carousel-container",
        "a-carousel",
    }
)
_AMZ_IGNORED_IDS = frozenset(
    {
        "listprice",
        "priceblock_listprice",
        "taxinclusivemessage",
        "installmentcalculator_feature_div",
        "sns-base-price",
    }
)
_AMZ_PRIMARY_CONTAINERS = frozenset(
    {
        "corepricedisplay_desktop_feature_div",
        "coreprice_feature_div",
        "apex_desktop",
        "desktop_buybox",
        "buybox",
        "buyboxaccordion",
        "tp_price_block_total_price_ww",
    }
)
_AMZ_LEGACY_PRICE_IDS = frozenset(
    {
        "price_inside_buybox",
        "newbuyboxprice",
        "priceblock_dealprice",
        "priceblock_ourprice",
        "price",
        "tp_price_block_total_price_ww",
    }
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


def _extract_valid_price_text(raw: str | None) -> str | None:
    cleaned = _clean_text(raw)
    if not cleaned or "%" in cleaned:
        return None
    match = _PRICE_VALUE_RE.search(cleaned)
    if not match:
        return None
    value = match.group(0).strip()
    return value if any(ch.isdigit() for ch in value) else None


def format_price_parts(symbol: str | None, whole: str | None, fraction: str | None) -> str | None:
    """Combine Amazon split price parts (`R$`, `82,`, `59`) into a normalized raw string."""
    clean_whole = (_clean_text(whole) or "").strip().rstrip(",.")
    if not clean_whole or not any(ch.isdigit() for ch in clean_whole):
        return None
    clean_symbol = (_clean_text(symbol) or "R$").strip()
    clean_frac = re.sub(r"\D", "", _clean_text(fraction) or "") or "00"
    sep = "," if "R$" in clean_symbol.upper() else "."
    return f"{clean_symbol} {clean_whole}{sep}{clean_frac}".strip()


class _AmazonPriceBlock:
    def __init__(self, depth: int, priority: int) -> None:
        self.depth = depth
        self.priority = priority
        self.offscreen: list[str] = []
        self.symbol: list[str] = []
        self.whole: list[str] = []
        self.fraction: list[str] = []

    def resolve(self) -> str | None:
        # Prefer explicit whole+fraction parts (Amazon often leaves a-offscreen empty on .priceToPay)
        combined = format_price_parts(
            "".join(self.symbol),
            "".join(self.whole),
            "".join(self.fraction),
        )
        if combined:
            return combined
        return _extract_valid_price_text("".join(self.offscreen))


class _AmazonDOMPriceExtractor(HTMLParser):
    """DOM-aware Amazon price extractor that ignores strikethrough/list prices and carousels."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # Stack entries: (tag, id_lower, classes_lower_set, is_ignored_branch)
        self._stack: list[tuple[str, str, frozenset[str], bool]] = []
        self._active_price_blocks: list[_AmazonPriceBlock] = []
        self._active_direct_captures: list[tuple[int, int, list[str]]] = []  # (depth, priority, buffer)
        self.candidates: list[tuple[int, int, str]] = []  # (priority, order, price_text)
        self._order = 0

    def _is_ignored(self) -> bool:
        return bool(self._stack and self._stack[-1][3])

    def _in_primary_container(self) -> bool:
        return any(elem_id in _AMZ_PRIMARY_CONTAINERS for _, elem_id, _, _ in self._stack)

    def _in_selected_book_swatch(self) -> bool:
        in_swatches = any(elem_id in ("tmmswatches", "mediamatrix") for _, elem_id, _, _ in self._stack)
        if not in_swatches:
            return False
        return any("selected" in classes for _, _, classes, _ in self._stack)

    def _record_candidate(self, priority: int, raw_text: str | None) -> None:
        value = _extract_valid_price_text(raw_text)
        if value:
            self._order += 1
            self.candidates.append((priority, self._order, value))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        elem_id = attr_map.get("id", "").strip().lower()
        classes = frozenset(c.strip().lower() for c in attr_map.get("class", "").split() if c.strip())

        parent_ignored = self._is_ignored()
        is_strike = attr_map.get("data-a-strike", "").strip().lower() == "true"
        is_ignored_tag = tag_l in ("del", "s", "strike", "script", "style", "noscript")
        has_ignored_class = bool(classes & _AMZ_IGNORED_CLASSES) or any(
            "installment" in c or "carousel" in c or "similarities" in c for c in classes
        )
        has_ignored_id = elem_id in _AMZ_IGNORED_IDS or "carousel" in elem_id or "similarities" in elem_id

        ignored = parent_ignored or is_strike or is_ignored_tag or has_ignored_class or has_ignored_id

        if tag_l in _VOID_TAGS:
            return

        self._stack.append((tag_l, elem_id, classes, ignored))
        depth = len(self._stack)

        if ignored:
            return

        # Tier 1: .priceToPay / .apexPriceToPay (official sale price on modern Amazon pages)
        if "pricetopay" in classes or "apexpricetopay" in classes:
            prio = 1 if self._in_primary_container() else 2
            self._active_price_blocks.append(_AmazonPriceBlock(depth=depth, priority=prio))
            return

        # Tier 2 / 5: non-strikethrough .a-price block
        if "a-price" in classes:
            prio = 2 if self._in_primary_container() else 5
            self._active_price_blocks.append(_AmazonPriceBlock(depth=depth, priority=prio))
            return

        # Direct capture: standalone a-offscreen inside a primary container (not nested inside an active .a-price)
        if "a-offscreen" in classes and not self._active_price_blocks:
            prio = 2 if self._in_primary_container() else 6
            self._active_direct_captures.append((depth, prio, []))
            return

        # Tier 3: Selected book format swatch (e.g. Capa Comum R$ 82,59)
        if self._in_selected_book_swatch() and (
            "a-color-price" in classes or "slot-price" in classes
        ):
            self._active_direct_captures.append((depth, 3, []))
            return

        # Tier 4: Legacy buybox price IDs
        if elem_id in _AMZ_LEGACY_PRICE_IDS:
            prio = 2 if self._in_primary_container() else 4
            self._active_direct_captures.append((depth, prio, []))

    def handle_data(self, data: str) -> None:
        if not data or self._is_ignored():
            return

        if self._active_price_blocks:
            block = self._active_price_blocks[-1]
            # Check ancestor classes inside the active price block
            for _, _, classes, _ in reversed(self._stack[block.depth - 1 :]):
                if "a-offscreen" in classes:
                    block.offscreen.append(data)
                    break
                if "a-price-symbol" in classes:
                    block.symbol.append(data)
                    break
                if "a-price-whole" in classes:
                    block.whole.append(data)
                    break
                if "a-price-fraction" in classes:
                    block.fraction.append(data)
                    break

        for _, _, buf in self._active_direct_captures:
            buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS or not self._stack:
            return

        # Unwind stack to matching open tag (handles slightly malformed real-world HTML gracefully)
        match_idx = None
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag_l:
                match_idx = idx
                break
        if match_idx is None:
            return

        target_depth = match_idx + 1
        while self._active_price_blocks and self._active_price_blocks[-1].depth >= target_depth:
            block = self._active_price_blocks.pop()
            self._record_candidate(block.priority, block.resolve())

        while self._active_direct_captures and self._active_direct_captures[-1][0] >= target_depth:
            _, prio, buf = self._active_direct_captures.pop()
            self._record_candidate(prio, "".join(buf))

        del self._stack[match_idx:]

    def best_price(self) -> str | None:
        if not self.candidates:
            return None
        self.candidates.sort(key=lambda item: (item[0], item[1]))
        return self.candidates[0][2]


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
    """Extract title, current sale price (ignoring strikethrough list prices), and availability."""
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

    extractor = _AmazonDOMPriceExtractor()
    extractor.feed(html)
    extractor.close()
    raw_price = extractor.best_price()

    if not raw_price:
        parts = _AMZ_WHOLE_FRAC_RE.search(html)
        if parts:
            raw_price = format_price_parts(parts.group(1), parts.group(2), parts.group(3))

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
