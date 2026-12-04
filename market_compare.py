"""
Title-Verified Multi-Store Egyptian Market Price Comparison
Only accepts a competitor price if the store's product card title genuinely shares
key product tokens with the Amazon item (eliminating false matches like Raya=99 for Play-Doh).
"""

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Set, Tuple
from urllib.parse import quote_plus
from bs4 import BeautifulSoup
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}

STOP_WORDS = {
    "من", "في", "على", "مع", "الي", "إلى", "عن", "أو", "و", "لـ", "ال",
    "اسود", "أسود", "ابيض", "أبيض", "رمادي", "ازرق", "أزرق", "احمر", "أحمر",
    "قطع", "قطعة", "عبوة", "حجم", "متر", "سم", "جنيه", "مع", "جديد",
    "for", "with", "and", "the", "black", "white", "grey", "gray", "pack", "pcs",
}


def _tokens(text: str) -> Set[str]:
    words = re.findall(r"[\w\u0600-\u06FF]{2,}", text.lower())
    return {w for w in words if w not in STOP_WORDS and not w.isdigit()}


def _parse_num(text: str) -> float:
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _query_store_matched(
    store_name: str, url: str, target_tokens: Set[str], low: float, high: float
) -> Optional[Tuple[float, str]]:
    try:
        r = requests.get(url, headers=HEADERS, timeout=6)
        if not r.ok:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        candidates: List[float] = []

        # Inspect product cards rather than grabbing arbitrary page numbers
        cards = soup.select("article, div.product-item, li.product-item, div.product, div[data-product-id]")
        for card in cards[:15]:
            card_text = card.get_text(" ", strip=True)
            card_toks = _tokens(card_text)
            overlap = len(target_tokens & card_toks)
            # Require at least 2 meaningful shared keywords (or 1 if query only had 1-2 tokens)
            min_needed = 2 if len(target_tokens) >= 3 else 1
            if overlap < min_needed:
                continue

            for m in re.findall(r'(\d[\d,]{1,7}(?:\.\d{1,2})?)\s*(?:EGP|LE|ج\.م|جنيه)', card_text, flags=re.I):
                val = _parse_num(m)
                if low <= val <= high:
                    candidates.append(val)

        if candidates:
            return (min(candidates), store_name)
    except Exception:
        pass
    return None


def fetch_egypt_market_min(product_name: str, reference_price: float) -> Tuple[Optional[float], str]:
    target_tokens = _tokens(" ".join(product_name.split()[:8]))
    if not target_tokens:
        return None, "لا يوجد مطابق محلي"

    short_query = " ".join(product_name.split()[:5])
    q = quote_plus(short_query)
    low_bound = max(30.0, reference_price * 0.4)
    high_bound = max(500.0, reference_price * 5.0)

    stores = [
        ("EGPrices", f"https://www.egprices.com/en/search?q={q}"),
        ("Noon", f"https://www.noon.com/egypt-en/search/?q={q}"),
        ("B.TECH", f"https://btech.com/en/catalogsearch/result/?q={q}"),
        ("Jumia", f"https://www.jumia.com.eg/catalog/?q={q}"),
        ("2B", f"https://2b.com.eg/en/catalogsearch/result/?q={q}"),
        ("Carrefour", f"https://www.carrefouregypt.com/mafegy/en/v4/search?keyword={q}"),
        ("Raya", f"https://www.rayashop.com/en/catalogsearch/result/?q={q}"),
        ("Dream2000", f"https://dream2000.com/en/catalogsearch/result/?q={q}"),
    ]

    found: List[Tuple[float, str]] = []
    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        futures = [
            pool.submit(_query_store_matched, name, url, target_tokens, low_bound, high_bound)
            for name, url in stores
        ]
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                found.append(res)

    if found:
        summary = ", ".join(f"{src}:{p:,.0f}" for p, src in sorted(found))
        print(f"[Market-Matched] {short_query[:30]} -> {summary}")
        best_price, best_src = min(found, key=lambda x: x[0])
        return best_price, best_src

    return None, "سعر أمازون"
