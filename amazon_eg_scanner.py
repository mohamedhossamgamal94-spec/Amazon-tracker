"""
Balanced Multi-Category Amazon.eg Scanner
Scans diverse Amazon.eg search & deal feeds across Electronics, Laptops, Appliances,
Stationery/Notebooks, Mobiles, Watches, Tools, and Toys — capping per-category items
so no single category dominates the dashboard.
"""

import time
from typing import Dict, List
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


def _parse_egp(text: str) -> float:
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _scrape_feed(category_name: str, url: str, max_items: int = 8) -> List[Dict]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if not resp.ok:
            return []
    except Exception:
        return []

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
        price_el = (
            card.select_one("span.a-price span.a-offscreen")
            or card.select_one("span._cDEzb_p13n-sc-price_3mJ9Z")
            or card.select_one("span.p13n-sc-price")
        )
        was_el = card.select_one("span.a-text-price span.a-offscreen")
        img_el = card.select_one("img")

        name = title_el.get_text(strip=True) if title_el else asin
        current_price = _parse_egp(price_el.get_text(strip=True)) if price_el else 0.0
        was_price = _parse_egp(was_el.get_text(strip=True)) if was_el else current_price
        image_url = img_el.get("src", "") if img_el else ""

        if current_price <= 0:
            continue

        baseline = max(current_price, was_price)
        items.append({
            "id": asin,
            "name": name,
            "category": category_name,
            "currentPrice": current_price,
            "wasPrice": baseline,
            "avg90": baseline,
            "minHist": current_price,
            "marketMin": baseline,
            "history": [baseline, current_price],
            "imageUrl": image_url,
            "sellerName": "Amazon.eg",
            "sellerRating": 85.0,
            "sellerReviews": 10,
            "isAmazonOrFba": False,
        })

    # Prioritize items with actual discounts within each category, capped at max_items
    items.sort(key=lambda x: (x["wasPrice"] - x["currentPrice"]) / max(1.0, x["wasPrice"]), reverse=True)
    return items[:max_items]


def scan_all_amazon_eg_departments(delay_seconds: float = 0.8) -> List[Dict]:
    all_items: List[Dict] = []
    for idx, (cat_name, url) in enumerate(AMAZON_EG_FEEDS):
        batch = _scrape_feed(cat_name, url, max_items=8)
        print(f"[Scanner] {cat_name}: {len(batch)} items")
        all_items.extend(batch)
        if idx < len(AMAZON_EG_FEEDS) - 1:
            time.sleep(delay_seconds)
    return all_items
