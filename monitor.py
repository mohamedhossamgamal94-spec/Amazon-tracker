"""
24/7 All-Category Amazon Deal Monitor
Features: Keepa Deals API + Egyptian Market Comparison + Direct Buy Link + Product Photo Alerts + GitHub Actions (--once)
"""

import argparse
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus
import requests
from detector import evaluate_product
from market_compare import fetch_egypt_market_min
from amazon_eg_scanner import scan_all_amazon_eg_departments

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "price_history.db"
CONFIG_PATH = BASE_DIR / "config.json"
EXPORT_PATH = BASE_DIR / "deals_export.json"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS price_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asin TEXT NOT NULL,
                price REAL NOT NULL,
                was_price REAL,
                recorded_at TEXT NOT NULL
            )
            """
        )


def load_config():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    # Allow GitHub Actions Secrets to override config.json safely
    if os.getenv("KEEPA_API_KEY"):
        cfg["keepa_api_key"] = os.getenv("KEEPA_API_KEY")
    if os.getenv("WHATSAPP_PHONE"):
        cfg.setdefault("notifications", {})["whatsapp_phone"] = os.getenv("WHATSAPP_PHONE")
    if os.getenv("WHATSAPP_APIKEY"):
        cfg.setdefault("notifications", {})["whatsapp_callmebot_apikey"] = os.getenv("WHATSAPP_APIKEY")
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        cfg.setdefault("notifications", {})["telegram_bot_token"] = os.getenv("TELEGRAM_BOT_TOKEN")
    if os.getenv("TELEGRAM_CHAT_ID"):
        cfg.setdefault("notifications", {})["telegram_chat_id"] = os.getenv("TELEGRAM_CHAT_ID")
    return cfg


def _keepa_image_url(images_csv: str) -> str:
    if not images_csv:
        return ""
    first_img = images_csv.split(",")[0].strip()
    return f"https://images-na.ssl-images-amazon.com/images/I/{first_img}" if first_img else ""


def fetch_keepa_all_category_deals(api_key: str, domain_id: int = 1, min_delta_pct: int = 20):
    if not api_key or api_key == "YOUR_KEEPA_API_KEY":
        return []
    selection = {
        "page": 0,
        "domainId": domain_id,
        "priceTypes": [0],
        "deltaPercentRange": [min_delta_pct, 99],
        "isRangeEnabled": True,
        "sortType": 4,
    }
    resp = requests.get(
        "https://api.keepa.com/deal",
        params={"key": api_key, "selection": json.dumps(selection)},
        timeout=20,
    )
    resp.raise_for_status()
    deals = resp.json().get("deals", {}).get("dr", [])
    results = []
    for d in deals[:40]:
        asin = d.get("asin")
        curr_arr = d.get("current", [])
        avg_arr = d.get("avg", [])
        current = (curr_arr[0] if curr_arr and curr_arr[0] > 0 else -1) / 100.0
        avg90 = (avg_arr[0][0] if avg_arr and avg_arr[0] and avg_arr[0][0] > 0 else current) / 100.0
        if not asin or current <= 0:
            continue
        results.append({
            "id": asin,
            "name": d.get("title", asin),
            "category": "كل الأقسام",
            "currentPrice": current,
            "wasPrice": avg90 * 1.25,
            "avg90": avg90,
            "minHist": current,
            "marketMin": avg90,
            "imageUrl": _keepa_image_url(d.get("image", "")),
            "sellerName": d.get("sellerName") or "بائع خارجي",
            "sellerRating": 95.0 if d.get("isAmazon") else 82.0,
            "sellerReviews": 1000 if d.get("isAmazon") else 15,
            "isAmazonOrFba": bool(d.get("isAmazon") or d.get("isFBA")),
            "history": [avg90, current],
        })
    return results


def fetch_amazon_product_keepa(asin: str, api_key: str, domain_id: int = 1):
    if not api_key or api_key == "YOUR_KEEPA_API_KEY":
        return None
    resp = requests.get(
        "https://api.keepa.com/product",
        params={"key": api_key, "domain": domain_id, "asin": asin, "stats": 90},
        timeout=15,
    )
    resp.raise_for_status()
    products = resp.json().get("products") or []
    if not products:
        return None
    p = products[0]
    stats = p.get("stats", {})
    current = (stats.get("current", [-1])[0] or -1) / 100.0
    avg90 = (stats.get("avg90", [-1])[0] or current) / 100.0
    min_hist = (stats.get("min", [[0, -1]])[0][1] or avg90) / 100.0
    is_amz = bool(p.get("availabilityAmazon", -1) >= 0)
    return {
        "id": asin,
        "name": p.get("title", asin),
        "category": p.get("rootCategory", "عام"),
        "currentPrice": current,
        "wasPrice": avg90 * 1.25,
        "avg90": avg90,
        "minHist": min_hist,
        "marketMin": avg90,
        "imageUrl": _keepa_image_url(p.get("imagesCSV", "")),
        "sellerName": "Amazon" if is_amz else "بائع خارجي",
        "sellerRating": 99.0 if is_amz else 85.0,
        "sellerReviews": 5000 if is_amz else 20,
        "isAmazonOrFba": is_amz,
        "history": [avg90, min_hist, current],
    }


def send_telegram_alert(cfg: dict, message: str, image_url: str = ""):
    notif = cfg.get("notifications", {})
    if not notif.get("telegram_enabled"):
        return
    token = notif.get("telegram_bot_token")
    chat_id = notif.get("telegram_chat_id")
    if not token or token == "YOUR_BOT_TOKEN":
        return
    if image_url:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto",
            json={"chat_id": chat_id, "photo": image_url, "caption": message, "parse_mode": "HTML"},
            timeout=15,
        )
    else:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
            timeout=15,
        )


def send_whatsapp_alert(cfg: dict, message: str):
    notif = cfg.get("notifications", {})
    if not notif.get("whatsapp_enabled"):
        return
    phone = notif.get("whatsapp_phone")
    apikey = notif.get("whatsapp_callmebot_apikey")
    if not phone or not apikey or apikey == "YOUR_CALLMEBOT_APIKEY":
        return
    url = (
        f"https://api.callmebot.com/whatsapp.php"
        f"?phone={quote_plus(phone)}&text={quote_plus(message)}&apikey={quote_plus(apikey)}"
    )
    try:
        r = requests.get(url, timeout=15)
        print(f"WhatsApp status={r.status_code}")
    except Exception as exc:
        print(f"WhatsApp error={exc}")
    time.sleep(3)


def record_snapshot(asin: str, price: float, was_price: float):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO price_snapshots (asin, price, was_price, recorded_at) VALUES (?, ?, ?, ?)",
            (asin, price, was_price, datetime.now(timezone.utc).isoformat()),
        )


def run_once(cfg: dict):
    thresholds = cfg.get("thresholds", {})
    api_key = cfg.get("keepa_api_key", "")
    domain = cfg.get("amazon_domain", "amazon.eg")
    candidates = []

    if cfg.get("scan_keepa_deals", False):
        candidates.extend(fetch_keepa_all_category_deals(api_key, min_delta_pct=thresholds.get("real_deal_min_pct", 15)))

    if cfg.get("scan_all_amazon_eg_departments", True):
        candidates.extend(scan_all_amazon_eg_departments())

    for asin in cfg.get("watchlist_asins", []):
        p = fetch_amazon_product_keepa(asin, api_key)
        if p:
            candidates.append(p)

    exported = []
    seen = set()
    market_checks = 0
    wa_sent = 0
    max_wa = int(cfg.get('notifications', {}).get('max_whatsapp_per_run', 5))
    for product in candidates:
        if product["id"] in seen or product["currentPrice"] <= 0:
            continue
        seen.add(product["id"])

        # Check multi-store Egyptian market for discounted items or top 35 items
        has_discount = product["wasPrice"] > product["currentPrice"] * 1.15
        if has_discount or market_checks < 35:
            market_checks += 1
            eg_price, eg_source = fetch_egypt_market_min(product["name"], product["currentPrice"])
        else:
            eg_price, eg_source = None, "Amazon Baseline"
        if eg_price:
            product["marketMin"] = eg_price
            product["avg90"] = eg_price
            product["history"] = [eg_price, product["currentPrice"]]
            product["competitorSource"] = eg_source
        else:
            product["competitorSource"] = eg_source

        record_snapshot(product["id"], product["currentPrice"], product["wasPrice"])
        verdict = evaluate_product(
            asin=product["id"],
            name=product["name"],
            current_price=product["currentPrice"],
            was_price=product["wasPrice"],
            history_prices=product["history"],
            market_min_price=product["marketMin"],
            category=str(product.get("category", "عام")),
            seller_name=product.get("sellerName", "Amazon"),
            seller_rating_pct=product.get("sellerRating", 95.0),
            seller_reviews=product.get("sellerReviews", 100),
            is_amazon_or_fba=product.get("isAmazonOrFba", True),
            glitch_drop_pct=thresholds.get("price_glitch_drop_pct", 55),
            real_deal_pct=thresholds.get("real_deal_min_pct", 15),
            fake_inflation_pct=thresholds.get("fake_list_inflation_pct", 20),
        )
        product["verdictType"] = verdict.verdict_type
        product["score"] = verdict.score
        product["realDiscountPct"] = verdict.real_discount_vs_avg_pct
        exported.append(product)

        if verdict.verdict_type in ("GLITCH", "REAL"):
            buy_url = f"https://www.{domain}/dp/{product['id']}"
            img_url = product.get("imageUrl", "")
            short_name = verdict.name[:85] + ("..." if len(verdict.name) > 85 else "")
            plain_msg = (
                f"[{verdict.verdict_type}] {short_name}\n"
                f"السعر: {product['currentPrice']:,.0f} ج.م | السوق ({product['competitorSource']}): {product['marketMin']:,.0f} ج.م\n"
                f"الخصم: {verdict.real_discount_vs_avg_pct:.0f}% | {buy_url}"
            )
            if wa_sent < max_wa:
                send_whatsapp_alert(cfg, plain_msg)
                wa_sent += 1
            tg_msg = (
                f"<b>{verdict.verdict_type}</b> | {verdict.name}\n"
                f"السعر: <b>{product['currentPrice']:,.0f}</b> | السوق ({product['competitorSource']}): {product['marketMin']:,.0f}\n"
                f"{verdict.reason}\n"
                f"<a href='{buy_url}'>شراء مباشر من أمازون</a>"
            )
            send_telegram_alert(cfg, tg_msg, image_url=img_url)

    print(f"Scan complete: {len(exported)} unique products evaluated.")
    rank = {"GLITCH": 0, "REAL": 1, "FAKE": 2}
    exported.sort(key=lambda x: (rank.get(x.get("verdictType", "FAKE"), 2), -float(x.get("realDiscountPct", 0))))
    if exported:
        EXPORT_PATH.write_text(json.dumps({"deals": exported}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Run a single scan cycle (ideal for GitHub Actions)")
    args = parser.parse_args()

    init_db()
    config = load_config()
    if args.once:
        run_once(config)
    else:
        interval = max(1, int(config.get("poll_interval_minutes", 5))) * 60
        print("Amazon All-Category Deal Monitor started. Press Ctrl+C to stop.")
        while True:
            run_once(config)
            time.sleep(interval)
