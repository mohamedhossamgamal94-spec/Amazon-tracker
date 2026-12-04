"""
Strict Title & Model-Verified Egyptian Market Price Comparison
Rejects weak keyword overlaps (e.g. matching a 10 EGP snack with a 99 EGP bundle)
by requiring >=60% meaningful token overlap AND matching numeric model/size tokens when present.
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
    "قطع", "قطعة", "عبوة", "حجم", "متر", "سم", "جنيه", "جديد", "اصلي", "أصلي",
    "for", "with", "and", "the", "black", "white", "grey", "gray", "pack", "pcs", "new",
}


def _extract_tokens(text: str) -> Tuple[Set[str], Set[str]]:
    words = re.findall(r"[\w\u0600-\u06FF]{2,}", text.lower())
    word_tokens = {w for w in words if w not in STOP_WORDS and not w.isdigit()}
    # Extract numbers/sizes/models (e.g. 128gb, 500ml, 1000xm5, 27, 65w)
    spec_tokens = set(re.findall(r"[a-z0-9]*\d{2,4}[a-z0-9]*", text.lower()))
    return word_tokens, spec_tokens


def _parse_num(text: str) -> float:
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0


def _query_store_matched(
    store_name: str,
    url: str,
    target_words: Set[str],
    target_specs: Set[str],
    low: float,
    high: float,
) -> Optional[Tuple[float, str]]:
    try:
        r = requests.get(url, headers=HEADERS, timeout=6)
        if not r.ok:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        cards = soup.select("article, div.product-item, li.product-item, div.product, div[data-product-id]")
        if not cards:
            return None

        candidates: List[float] = []
        for card in cards[:12]:
            card_text = card.get_text(" ", strip=True)
            card_words, card_specs = _extract_tokens(card_text)
            if not target_words:
                continue

            overlap_ratio = len(target_words & card_words) / len(target_words)
            min_words = 2 if len(target_words) >= 2 else 1
            if len(target_words & card_words) < min_words or overlap_ratio < 0.60:
                continue

            # If Amazon title specifies numeric specs/sizes/models, require at least one spec match
            if target_specs and not (target_specs & card_specs):
                continue

            for m in re.findall(r"(\d[\d,]{1,7}(?:\.\d{1,2})?)\s*(?:EGP|LE|ج\.م|جنيه)", card_text, flags=re.I):
                val = _parse_num(m)
                if low <= val <= high:
                    candidates.append(val)

        if candidates:
            return (min(candidates), store_name)
    except Exception:
        pass
    return None


def fetch_egypt_market_min(product_name: str, reference_price: float) -> Tuple[Optional[float], str]:
    short_title = " ".join(product_name.split()[:7])
    target_words, target_specs = _extract_tokens(short_title)
    if len(target_words) < 2:
        return None, "لا يوجد مطابق دقيق"

    short_query = " ".join(product_name.split()[:5])
    q = quote_plus(short_query)
    low_bound = max(15.0, reference_price * 0.35)
    high_bound = max(300.0, reference_price * 6.0)

    # Focus on server-rendered Egyptian stores that return HTML product cards without JS
    stores = [
        ("EGPrices", f"https://www.egprices.com/en/search?q={q}"),
        ("Jumia", f"https://www.jumia.com.eg/catalog/?q={q}"),
        ("2B", f"https://2b.com.eg/en/catalogsearch/result/?q={q}"),
        ("Raya", f"https://www.rayashop.com/en/catalogsearch/result/?q={q}"),
        ("Dream2000", f"https://dream2000.com/en/catalogsearch/result/?q={q}"),
    ]

    found: List[Tuple[float, str]] = []
    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        futures = [
            pool.submit(_query_store_matched, name, url, target_words, target_specs, low_bound, high_bound)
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

    return None, "لا يوجد مطابق دقيق"
