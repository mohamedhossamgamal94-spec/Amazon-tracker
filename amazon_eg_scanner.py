"""
Full-Category Amazon.eg Scanner
Scans Amazon.eg Today's Deals, Best Sellers, Movers & Shakers, and all major departments.
Computes per-category peer median prices to catch both sudden drops and underpriced listings
(even from new/unknown sellers with zero price history).
"""

import statistics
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

# All major Amazon.eg departments & deal hubs
AMAZON_EG_FEEDS = [
    ("عروض اليوم", "https://www.amazon.eg/gp/goldbox"),
    ("الأكثر مبيعاً - إلكترونيات", "https://www.amazon.eg/gp/bestsellers/electronics"),
    ("الأكثر مبيعاً - أجهزة منزلية ومطبخ", "https://www.amazon.eg/gp/bestsellers/kitchen"),
    ("الأكثر مبيعاً - كمبيوتر ولابتوب", "https://www.amazon.eg/gp/bestsellers/computers"),
    ("الأكثر مبيعاً - مستلزمات مكتبية وقرطاسية", "https://www.amazon.eg/gp/bestsellers/office-products"),
    ("الأكثر مبيعاً - موبايلات وتابلت", "https://www.amazon.eg/gp/bestsellers/wireless"),
    ("الأكثر مبيعاً - أدوات ومعدات", "https://www.amazon.eg/gp/bestsellers/hi"),
    ("الأكثر مبيعاً - ساعات وإكسسوارات", "https://www.amazon.eg/gp/bestsellers/watches"),
    ("الأكثر مبيعاً - ألعاب وهوايات", "https://www.amazon.eg/gp/bestsellers/toys"),
    ("الأكثر مبيعاً - رياضة ولياقة", "https://www.amazon.eg/gp/bestsellers/sports"),
    ("الأكثر مبيعاً - سوبر ماركت", "https://www.amazon.eg/gp/bestsellers/grocery"),
    ("الأكثر مبيعاً - عناية وجمال", "https://www.amazon.eg/gp/bestsellers/beauty"),
    ("الأكثر مبيعاً - مستلزمات سيارات", "https://www.amazon.eg/gp/bestsellers/automotive"),
    ("الأكثر ارتفاعاً في المبيعات", "https://www.amazon.eg/gp/movers-and-shakers"),
]


def _parse_egp(text: str) -> float:
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _scrape_feed(category_name: str, url: str, max_items: int = 25) -> List[Dict]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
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

        items.append({
            "id": asin,
            "name": name,
            "category": category_name,
            "currentPrice": current_price,
            "wasPrice": max(current_price, was_price),
            "imageUrl": image_url,
            "sellerName": "Amazon.eg",
            "sellerRating": 85.0,
            "sellerReviews": 10,
            "isAmazonOrFba": False,
        })
        if len(items) >= max_items:
            break

    if len(items) >= 3:
        peer_prices = [x["currentPrice"] for x in items]
        peer_median = statistics.median(peer_prices)
        min_p = min(peer_prices)
        for item in items:
            item["avg90"] = peer_median
            item["minHist"] = min_p
            item["marketMin"] = peer_median
            item["history"] = [peer_median, item["currentPrice"]]
    return items


def scan_all_amazon_eg_departments(delay_seconds: float = 1.5) -> List[Dict]:
    all_items: List[Dict] = []
    for idx, (cat_name, url) in enumerate(AMAZON_EG_FEEDS):
        batch = _scrape_feed(cat_name, url)
        all_items.extend(batch)
        if idx < len(AMAZON_EG_FEEDS) - 1:
            time.sleep(delay_seconds)
    return all_items
