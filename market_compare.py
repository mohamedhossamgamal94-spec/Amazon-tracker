"""
Multi-Store Egyptian Market Price Comparison (Parallel Lookup)
Checks ALL configured stores (EGPrices, Noon, B.TECH, Jumia, 2B, Carrefour, Raya, Dream 2000)
plus a general EGP web search fallback, returning the lowest realistic market price and source.
"""

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Tuple
from urllib.parse import quote_plus
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _extract_prices(html: str, min_reasonable: float, max_reasonable: float) -> List[float]:
    patterns = [
        r'"price"\s*:\s*"?(\d+(?:\.\d+)?)"?',
        r'(\d[\d,]{1,7}(?:\.\d{1,2})?)\s*(?:EGP|LE|ج\.م|جنيه)',
    ]
    prices: List[float] = []
    for pat in patterns:
        for m in re.findall(pat, html, flags=re.IGNORECASE):
            try:
                val = float(m.replace(",", ""))
                if min_reasonable <= val <= max_reasonable:
                    prices.append(val)
            except ValueError:
                continue
    return prices


def _query_store(name: str, url: str, low: float, high: float) -> Optional[Tuple[float, str]]:
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if not r.ok:
            return None
        ps = _extract_prices(r.text, low, high)
        if ps:
            return (min(ps), name)
    except Exception:
        pass
    return None


def fetch_egypt_market_min(product_name: str, reference_price: float) -> Tuple[Optional[float], str]:
    """
    Queries all Egyptian stores in parallel and returns (lowest_price, store_name).
    Never stops at the first store — collects all available prices and picks the lowest realistic one.
    """
    short_query = " ".join(product_name.split()[:5])
    q = quote_plus(short_query)
    low_bound = max(30.0, reference_price * 0.35)
    high_bound = max(500.0, reference_price * 6.0)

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
        futures = [pool.submit(_query_store, name, url, low_bound, high_bound) for name, url in stores]
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                found.append(res)

    # General web EGP fallback if no store returned a price
    if not found:
        web_res = _query_store(
            "Web EGP",
            f"https://html.duckduckgo.com/html/?q={quote_plus(short_query + ' سعر مصر جنيه')}",
            low_bound,
            high_bound,
        )
        if web_res:
            found.append(web_res)

    if found:
        summary = ", ".join(f"{src}:{p:,.0f}" for p, src in sorted(found))
        print(f"[Market] {short_query[:30]} -> {summary}")
        best_price, best_src = min(found, key=lambda x: x[0])
        return best_price, best_src

    return None, "Amazon Baseline"
