"""
Amazon Deal & Price Glitch Detector (Always alerts on real glitches/deals regardless of seller; attaches seller note for user decision)
"""

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class DealVerdict:
    asin: str
    name: str
    category: str
    seller_name: str
    seller_note: str
    verdict_type: str  # "GLITCH", "REAL", "FAKE"
    score: int
    claimed_discount_pct: float
    real_discount_vs_avg_pct: float
    vs_market_pct: float
    list_inflation_pct: float
    reason: str


def evaluate_product(
    asin: str,
    name: str,
    current_price: float,
    was_price: Optional[float],
    history_prices: List[float],
    market_min_price: Optional[float],
    category: str = "عام",
    seller_name: str = "Amazon",
    seller_rating_pct: float = 98.0,
    seller_reviews: int = 500,
    is_amazon_or_fba: bool = True,
    glitch_drop_pct: float = 55.0,
    real_deal_pct: float = 15.0,
    fake_inflation_pct: float = 20.0,
) -> DealVerdict:
    current = max(1.0, float(current_price))
    was = max(current, float(was_price or current))
    avg90 = sum(history_prices) / len(history_prices) if history_prices else current
    avg90 = max(1.0, avg90)
    min_hist = min(history_prices) if history_prices else current
    market_min = max(1.0, float(market_min_price or avg90))

    claimed_discount = ((was - current) / was) * 100.0
    real_discount_vs_avg = ((avg90 - current) / avg90) * 100.0
    vs_market = ((market_min - current) / market_min) * 100.0
    list_inflation = ((was - avg90) / avg90) * 100.0

    is_trusted_seller = is_amazon_or_fba or (seller_rating_pct >= 88.0 and seller_reviews >= 30)
    seller_note = (
        f"بائع موثوق ({seller_name})"
        if is_trusted_seller
        else f"بائع غير معروف ({seller_name} - {seller_reviews} مراجعة) — القرار لك"
    )

    if real_discount_vs_avg >= glitch_drop_pct and vs_market >= 35.0:
        verdict_type = "GLITCH"
        score = min(99, round(78 + real_discount_vs_avg * 0.25))
        reason = (
            f"غلطة تسعير / هبوط ضخم {real_discount_vs_avg:.1f}% عن متوسط 90 يوم "
            f"({avg90:,.0f}) وأرخص من السوق ({market_min:,.0f}) بـ {vs_market:.1f}%. [{seller_note}]"
        )
    elif real_discount_vs_avg >= real_deal_pct and vs_market >= 5.0:
        verdict_type = "REAL"
        score = min(95, round(62 + real_discount_vs_avg * 0.9 + (10 if current <= min_hist else 0)))
        reason = (
            f"عرض حقيقي يستاهل: توفير فعلي {real_discount_vs_avg:.1f}% عن متوسط 90 يوم "
            f"وأرخص من المنافسين ({market_min:,.0f}) بـ {vs_market:.1f}%. [{seller_note}]"
        )
    else:
        verdict_type = "FAKE"
        score = max(8, round(40 - max(0.0, list_inflation) * 0.5 + real_discount_vs_avg))
        inflation_note = (
            f"تضخيم سعر الشطب بنسبة {list_inflation:.1f}% فوق المتوسط الفعلي ({avg90:,.0f}) للإغراء. "
            if list_inflation >= fake_inflation_pct
            else ""
        )
        reason = (
            f"{inflation_note}السعر الحالي ({current:,.0f}) قريب من المتوسط الفعلي ({avg90:,.0f}) والسوق ({market_min:,.0f})."
        )

    return DealVerdict(
        asin=asin,
        name=name,
        category=category,
        seller_name=seller_name,
        seller_note=seller_note,
        verdict_type=verdict_type,
        score=score,
        claimed_discount_pct=round(claimed_discount, 1),
        real_discount_vs_avg_pct=round(real_discount_vs_avg, 1),
        vs_market_pct=round(vs_market, 1),
        list_inflation_pct=round(list_inflation, 1),
        reason=reason,
    )
