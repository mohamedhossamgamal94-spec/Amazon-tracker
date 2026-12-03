"""
Lightweight Egyptian Market Price Comparison (Noon / B.TECH / Jumia best-effort lookup)
Falls back safely if a site blocks automated requests.
"""

import re
from typing import Optional, Tuple
from urllib.parse import quote_plus
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "ar-EG,ar;q=0.9,en;q=0.8",
}


def _extract_prices(html: str, min_reasonable: float, max_reasonable: float):
    # Extract numeric EGP prices from JSON-LD or price spans
    matches = re.findall(r'"price"\s*:\s*"?(\d+(?:\.\d+)?)"?', html)
    prices = []
    for m in matches:
        try:
            val = float(m)
            if min_reasonable <= val <= max_reasonable:
                prices.append(val)
        except ValueError:
            continue
    return prices


def fetch_egypt_market_min(product_name: str, reference_price: float) -> Tuple[Optional[float], str]:
    """
    Returns (lowest_competitor_price, source_name) or (None, 'Keepa Avg') on fallback.
    """
    short_query = " ".join(product_name.split()[:5])
    low_bound = max(50.0, reference_price * 0.25)
    high_bound = max(500.0, reference_price * 2.5)
    found = []

    # 1. B.TECH search check
    try:
        r = requests.get(
            f"https://btech.com/en/catalogsearch/result/?q={quote_plus(short_query)}",
            headers=HEADERS,
            timeout=8,
        )
        if r.ok:
            ps = _extract_prices(r.text, low_bound, high_bound)
            if ps:
                found.append((min(ps), "B.TECH"))
    except Exception:
        pass

    # 2. Jumia Egypt search check
    try:
        r = requests.get(
            f"https://www.jumia.com.eg/catalog/?q={quote_plus(short_query)}",
            headers=HEADERS,
            timeout=8,
        )
        if r.ok:
            ps = _extract_prices(r.text, low_bound, high_bound)
            if ps:
                found.append((min(ps), "Jumia"))
    except Exception:
        pass

    if found:
        best_price, best_src = min(found, key=lambda x: x[0])
        return best_price, best_src
    return None, "Keepa Market Avg"
