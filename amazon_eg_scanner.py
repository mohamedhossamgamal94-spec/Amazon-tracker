"""
Balanced Multi-Category Amazon.eg Scanner
Includes Captcha detection, clean whole+fraction price parsing, honest seller defaults,
and product-page enrichment for top deal candidates.
"""

import re
import time
from typing import Dict, List, Optional, Tuple
from bs4 import BeautifulSoup
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}

AMAZON_EG_FEEDS = [
    ("إلكترونيات وصوتيات", "https://www.amazon.eg/s?k=%D8%B3%D9%85%D8%A7%D8%B9%D8%A9+%D8%A8%D9%84%D9%88%D8%AA%D9%88%D8%AB+%D8%B4%D8%A7%D8%AD%D9%86+%D8%A8%D8%A7%D9%88%D8%B1+%D8%A8%D8%A7%D9%86%D9%83"),
    ("لابتوب وكمبيوتر", "https://www.amazon.eg/s?k=%D9%84%D8%A7%D8%A8%D8%AA%D9%88%D8%A8+%D8%B4%D8%A7%D8%B4%D8%A9+%D9%83%D9%85%D8%A8%D9%8A%D9%88%D8%AA%D8%B1+SSD"),
    ("أجهزة منزلية ومطبخ", "https://www.amazon.eg/s?k=%D9%82%D9%84%D8%A7%D9%8A%D8%A9+%D9%87%D9%88%D8%A7%D8%A6%D9%8A%D8%A9+%D9%85%D8%A7%D9%83%D9%8A%D9%86%D8%A9+%D9%82%D9%87%D9%88%D8%A9+%D8%AB%D9%84%D8%A7%D8%AC%D8%A9"),
    ("قرطاسية وكشاكيل", "https://www.amazon.eg/s?k=%D9%83%D8%B4%D9%83%D9%88%D9%84+%D8%B3%D9%84%D9%83+A4+%D8%AF%D9%81%D8%AA%D8%B1"),
    ("موبايلات وتابلت", "https://www.amazon.eg/s?k=%D9%85%D9%88%D8%A8%D8%A7%D9%8A%D9%84+%D8%B3%D8%A7%D9%85%D8%B3%D9%88%D9%86%D8%AC+%D8%B4%D8%A7%D9%88%D9%85%D9%8A+%D8%AA%D8%A7%D8%A8%D9%84%D8%AA"),
    ("ساعات وإكسسوارات", "https://www.amazon.eg/s?k=%D8%B3%D8%A7%D8%B9%D8%A9+%D8%B0%D9%83%D9%8A%D8%A9+smartwatch"),
    ("أدوات ومعدات", "https://www.amazon.eg/s?k=%D8%B4%D9%86%D9%8A%D9%88%D8%B1+%D8%B7%D9%82%D9%85+%D8%B9%D8%AF%D8%A9+%D9%85%D9%8A%D8%B2%D8%A7%D9%86"),
    ("ألعاب وهوايات", "https://www.amazon.eg/gp/bestsellers/toys"),
]


def _is_captcha_page(html: str) -> bool:
    low = html.lower()
    markers = (
        "type the characters you see in this image",
        "api-services-support@amazon.com",
        "opfcaptcha",
        "enter the characters you see below",
        "robot check",
    )
    return any(m in low for m in markers)


def _parse_egp(text: str) -> float:
    if not text:
        return 0.0
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?", text.replace("\xa0", " "))
    if not m:
        return 0.0
    whole = m.group(1).replace(",", "")
    frac = m.group(2) or "00"
    try:
        val = float(f"{whole}.{frac}")
        return val if 1.0 <= val <= 500000.0 else 0.0
    except ValueError:
        return 0.0


def _extract_card_price(card) -> float:
    offscreen = (
        card.select_one("span.a-price:not([data-a-strike='true']) span.a-offscreen")
        or card.select_one("span._cDEzb_p13n-sc-price_3mJ9Z")
        or card.select_one("span.p13n-sc-price")
    )
    if offscreen:
        val = _parse_egp(offscreen.get_text(strip=True))
        if val > 0:
            return val
    whole_el = card.select_one("span.a-price:not([data-a-strike='true']) span.a-price-whole")
    if whole_el:
        frac_el = card.select_one("span.a-price:not([data-a-strike='true']) span.a-price-fraction")
        whole_txt = whole_el.get_text(strip=True).rstrip(".٫")
        frac_txt = frac_el.get_text(strip=True) if frac_el else "00"
        return _parse_egp(f"{whole_txt}.{frac_txt}")
    return 0.0


def _extract_was_price(card, current_price: float) -> float:
    was_el = (
        card.select_one("span.a-price[data-a-strike='true'] span.a-offscreen")
        or card.select_one("span.a-text-price span.a-offscreen")
    )
    if was_el:
        val = _parse_egp(was_el.get_text(strip=True))
        if val > current_price:
            return val
    return current_price


def _scrape_feed(category_name: str, url: str, max_items: int = 8) -> Tuple[List[Dict], bool]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if not resp.ok:
            return [], False
        if _is_captcha_page(resp.text):
            return [], True
    except Exception:
        return [], False

    soup = BeautifulSoup(resp.text, "html.parser")
    cards = (
        soup.select('div[data-component-type="s-search-result"]')
        or soup.select("div.zg-grid-general-faceout")
        or soup.select("div[data-asin]")
    )

    items = []
    for card in cards:
        asin = (card.get("data-asin") or "").strip()
        if not asin:
            link_el = card.select_one('a[href*="/dp/"]')
            if link_el:
                parts = link_el.get("href", "").split("/dp/")
                if len(parts) > 1:
                    asin = parts[1].split("/")[0].split("?")[0].strip()
        if not asin or len(asin) != 10:
            continue

        title_el = (
            card.select_one("h2 a span")
            or card.select_one("h2 span")
            or card.select_one("div._cDEzb_p13n-sc-css-line-clamp-3_g3dy1")
            or card.select_one("a.a-link-normal span")
        )
        img_el = card.select_one("img")

        name = title_el.get_text(strip=True) if title_el else asin
        current_price = _extract_card_price(card)
        if current_price <= 0:
            continue
        was_price = _extract_was_price(card, current_price)
        image_url = img_el.get("src", "") if img_el else ""

        items.append({
            "id": asin,
            "name": name,
            "category": category_name,
            "currentPrice": current_price,
            "wasPrice": was_price,
            "avg90": current_price,
            "minHist": current_price,
            "marketMin": None,
            "history": [current_price],
            "imageUrl": image_url,
            "sellerName": "غير محدد (صفحة بحث)",
            "sellerRating": 0.0,
            "sellerReviews": 0,
            "isAmazonOrFba": False,
        })

    items.sort(key=lambda x: (x["wasPrice"] - x["currentPrice"]) / max(1.0, x["wasPrice"]), reverse=True)
    return items[:max_items], False


def enrich_product_page(asin: str) -> Optional[Dict]:
    """Fetch actual Amazon.eg product page for top candidates to verify real seller & wasPrice."""
    try:
        resp = requests.get(f"https://www.amazon.eg/dp/{asin}", headers=HEADERS, timeout=10)
        if not resp.ok or _is_captcha_page(resp.text):
            return None
        soup = BeautifulSoup(resp.text, "html.parser")

        seller_el = (
            soup.select_one("#sellerProfileTriggerId")
            or soup.select_one("#tabular-buybox .tabular-buybox-text[tabular-attribute-name='Sold by'] span")
            or soup.select_one("#merchant-info")
        )
        seller_name = seller_el.get_text(" ", strip=True) if seller_el else "غير محدد"
        if len(seller_name) > 50:
            seller_name = seller_name[:50] + "..."
        low_seller = seller_name.lower()
        is_amazon = ("amazon" in low_seller) or ("أمازون" in low_seller)

        price_el = soup.select_one("#corePriceDisplay_desktop_feature_div span.a-price:not([data-a-strike='true']) span.a-offscreen") or soup.select_one("#corePrice_feature_div span.a-offscreen")
        was_el = soup.select_one("#corePriceDisplay_desktop_feature_div span.basisPrice span.a-offscreen") or soup.select_one("span.a-price[data-a-strike='true'] span.a-offscreen")

        current_price = _parse_egp(price_el.get_text(strip=True)) if price_el else 0.0
        was_price = _parse_egp(was_el.get_text(strip=True)) if was_el else 0.0

        return {
            "sellerName": "Amazon.eg" if is_amazon else seller_name,
            "isAmazonOrFba": is_amazon,
            "sellerRating": 98.0 if is_amazon else 85.0,
            "sellerReviews": 1000 if is_amazon else 30,
            "currentPrice": current_price,
            "wasPrice": was_price,
        }
    except Exception:
        return None


def scan_all_amazon_eg_departments(delay_seconds: float = 0.8) -> Tuple[List[Dict], bool]:
    all_items: List[Dict] = []
    captcha_hits = 0
    for idx, (cat_name, url) in enumerate(AMAZON_EG_FEEDS):
        batch, hit_captcha = _scrape_feed(cat_name, url, max_items=8)
        if hit_captcha:
            captcha_hits += 1
            print(f"[Scanner] CAPTCHA detected on {cat_name}!")
        else:
            print(f"[Scanner] {cat_name}: {len(batch)} items")
        all_items.extend(batch)
        if idx < len(AMAZON_EG_FEEDS) - 1:
            time.sleep(delay_seconds)
    blocked = captcha_hits >= 3 and len(all_items) < 5
    return all_items, blocked
