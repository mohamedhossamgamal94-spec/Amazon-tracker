"""
Amazon Deal & Price Glitch Detector
Separates real Amazon price history (avg90) from competitor market prices (market_min),
and avoids false glitch verdicts when no real history or accurate competitor match exists.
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
    has_real_history: bool
    reason: str


def evaluate_product(
    asin: str,
    name: str,
    current_price: float,
    was_price: Optional[float],
    history_prices: List[float],
    market_min_price: Optional[float],
    category: str = "عام",
    seller_name: str = "غير محدد (صفحة بحث)",
    seller_rating_pct: float = 0.0,
    seller_reviews: int = 0,
    is_amazon_or_fba: bool = False,
    glitch_drop_pct: float = 45.0,
    real_deal_pct: float = 10.0,
    fake_inflation_pct: float = 20.0,
) -> DealVerdict:
    current = max(1.0, float(current_price))
    was = max(current, float(was_price or current))

    valid_hist = [float(p) for p in (history_prices or []) if p and float(p) > 0]
    has_real_history = len(valid_hist) >= 3
    avg90 = max(1.0, sum(valid_hist) / len(valid_hist)) if valid_hist else current
    min_hist = min(valid_hist) if valid_hist else current

    has_market_match = market_min_price is not None and float(market_min_price) > 0
    market_min = float(market_min_price) if has_market_match else 0.0

    claimed_discount = ((was - current) / was) * 100.0 if was > current else 0.0
    real_discount_vs_avg = ((avg90 - current) / avg90) * 100.0 if has_real_history else 0.0
    vs_market = ((market_min - current) / market_min) * 100.0 if has_market_match else 0.0
    list_inflation = ((was - avg90) / avg90) * 100.0 if has_real_history else 0.0

    is_trusted_seller = is_amazon_or_fba or (seller_rating_pct >= 88.0 and seller_reviews >= 30)
    if seller_name in ("غير محدد (صفحة بحث)", "", "بائع غير معروف"):
        seller_note = "البائع غير محدد من صفحة البحث — راجع صفحة المنتج قبل الشراء"
    elif is_trusted_seller:
        seller_note = f"بائع موثوق ({seller_name})"
    else:
        seller_note = f"بائع خارجي ({seller_name}) — راجع تقييمه بنفسك"

    # 1) GLITCH: requires real historical drop OR huge verified market undercut + strikethrough
    is_hist_glitch = has_real_history and real_discount_vs_avg >= glitch_drop_pct and (not has_market_match or vs_market >= 25.0)
    is_market_glitch = has_market_match and vs_market >= glitch_drop_pct and claimed_discount >= 40.0

    # 2) REAL DEAL: real drop vs Amazon history, OR verified strikethrough discount not beaten by market
    is_hist_real = has_real_history and real_discount_vs_avg >= real_deal_pct and (not has_market_match or vs_market >= 5.0)
    is_new_real = (not has_real_history) and claimed_discount >= real_deal_pct and (not has_market_match or vs_market >= 5.0)

    if is_hist_glitch or is_market_glitch:
        verdict_type = "GLITCH"
        drop_ref = max(real_discount_vs_avg, vs_market)
        score = min(98, round(75 + drop_ref * 0.25))
        market_txt = f" وأرخص من السوق ({market_min:,.0f} ج.م) بـ {vs_market:.1f}%" if has_market_match else ""
        hist_txt = f"عن متوسط السجل ({avg90:,.0f} ج.م)" if has_real_history else "مقارنة بالسوق المماثل"
        reason = f"هبوط كبير بنسبة {drop_ref:.1f}% {hist_txt}{market_txt}. [{seller_note}]"
    elif is_hist_real or is_new_real:
        verdict_type = "REAL"
        effective_disc = real_discount_vs_avg if has_real_history else claimed_discount
        score = min(94, round(60 + effective_disc * 0.8 + (8 if has_real_history and current <= min_hist else 0)))
        if has_real_history:
            market_txt = f" وأقل من المنافسين ({market_min:,.0f} ج.م) بـ {vs_market:.1f}%" if has_market_match else ""
            reason = f"عرض حقيقي: توفير {real_discount_vs_avg:.1f}% عن متوسط السجل ({avg90:,.0f} ج.م){market_txt}. [{seller_note}]"
        else:
            market_txt = f" وأقل من المنافسين ({market_min:,.0f} ج.م)" if has_market_match else ""
            reason = f"رصد جديد — خصم معلن {claimed_discount:.1f}% (بدلاً من {was:,.0f} ج.م){market_txt}. جاري بناء السجل التاريخي. [{seller_note}]"
    else:
        verdict_type = "FAKE"
        score = max(10, round(38 - max(0.0, list_inflation) * 0.4 + max(0.0, real_discount_vs_avg)))
        if claimed_discount <= 0.5 and not has_real_history:
            reason = "لا يوجد خصم معلن حالياً على أمازون، وجاري تجميع السجل التاريخي للمقارنة."
        elif has_real_history and list_inflation >= fake_inflation_pct:
            reason = f"تضخيم سعر الشطب بنسبة {list_inflation:.1f}% فوق المتوسط الفعلي ({avg90:,.0f} ج.م)، والسعر الحالي قريب من المعتاد."
        elif has_market_match and vs_market < 0:
            reason = f"السعر الحالي ({current:,.0f} ج.م) أعلى من أقل سعر منافس ({market_min:,.0f} ج.م) بـ {abs(vs_market):.1f}%."
        else:
            reason = f"السعر الحالي ({current:,.0f} ج.م) قريب من السعر المعتاد ({avg90:,.0f} ج.م) ولا يمثل خصماً قوياً."

    return DealVerdict(
        asin=asin,
        name=name,
        category=category,
        seller_name=seller_name,
        seller_note=seller_note,
        verdict_type=verdict_type,
        score=score,
        claimed_discount_pct=round(claimed_discount, 1),
        real_discount_vs_avg_pct=round(real_discount_vs_avg if has_real_history else claimed_discount, 1),
        vs_market_pct=round(vs_market, 1),
        list_inflation_pct=round(list_inflation, 1),
        has_real_history=has_real_history,
        reason=reason,
    )
