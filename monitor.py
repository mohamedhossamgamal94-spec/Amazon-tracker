"""
24/7 All-Category Amazon Deal Monitor
Features:
- Real SQLite price_history.db tracking (reads & builds avg90 over time)
- Product-page verification for top candidates (real seller + strikethrough wasPrice)
- Strict market comparison (never overwrites avg90)
- WhatsApp alert deduplication / cooldown
- Captcha & empty-run guard (never overwrites deals_export.json on failed scans)
"""

import argparse
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from urllib.parse import quote_plus
import requests
from detector import evaluate_product
from market_compare import fetch_egypt_market_min
from amazon_eg_scanner import enrich_product_page, scan_all_amazon_eg_departments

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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_history (
                asin TEXT PRIMARY KEY,
                last_alerted_at TEXT NOT NULL,
                last_price REAL NOT NULL,
                verdict_type TEXT NOT NULL
            )
            """
        )


def load_config():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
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


def get_price_history(asin: str, limit: int = 90):
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT price FROM price_snapshots WHERE asin = ? ORDER BY id DESC LIMIT ?",
            (asin, limit),
        ).fetchall()
    return [float(r[0]) for r in reversed(rows) if r[0] and float(r[0]) > 0]


def record_snapshot(asin: str, price: float, was_price: float):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO price_snapshots (asin, price, was_price, recorded_at) VALUES (?, ?, ?, ?)",
            (asin, price, was_price, datetime.now(timezone.utc).isoformat()),
        )


def should_send_alert(asin: str, current_price: float, verdict_type: str, cooldown_hours: int = 12) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT last_alerted_at, last_price, verdict_type FROM alert_history WHERE asin = ?",
            (asin,),
        ).fetchone()
    if not row:
        return True
    last_time_str, last_price, last_verdict = row
    try:
        last_time = datetime.fromisoformat(last_time_str)
    except ValueError:
        return True
    now = datetime.now(timezone.utc)
    # Re-alert only if cooldown elapsed, upgraded to GLITCH, or price dropped another 15%+
    if (now - last_time) >= timedelta(hours=cooldown_hours):
        return True
    if verdict_type == "GLITCH" and last_verdict != "GLITCH":
        return True
    if current_price <= float(last_price) * 0.85:
        return True
    return False


def record_alert(asin: str, current_price: float, verdict_type: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO alert_history (asin, last_alerted_at, last_price, verdict_type)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(asin) DO UPDATE SET
                last_alerted_at = excluded.last_alerted_at,
                last_price = excluded.last_price,
                verdict_type = excluded.verdict_type
            """,
            (asin, datetime.now(timezone.utc).isoformat(), current_price, verdict_type),
        )


def send_telegram_alert(cfg: dict, message: str, image_url: str = ""):
    notif = cfg.get("notifications", {})
    if not notif.get("telegram_enabled"):
        return
    token = notif.get("telegram_bot_token")
    chat_id = notif.get("telegram_chat_id")
    if not token or token == "YOUR_BOT_TOKEN":
        return
    try:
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
    except Exception as exc:
        print(f"Telegram error={exc}")


def send_whatsapp_alert(cfg: dict, message: str) -> bool:
    notif = cfg.get("notifications", {})
    if not notif.get("whatsapp_enabled"):
        return False
    phone = notif.get("whatsapp_phone")
    apikey = notif.get("whatsapp_callmebot_apikey")
    if not phone or not apikey or apikey == "YOUR_CALLMEBOT_APIKEY":
        return False
    url = (
        f"https://api.callmebot.com/whatsapp.php"
        f"?phone={quote_plus(phone)}&text={quote_plus(message)}&apikey={quote_plus(apikey)}"
    )
    ok = False
    try:
        r = requests.get(url, timeout=15)
        print(f"WhatsApp status={r.status_code}")
        ok = r.ok
    except Exception as exc:
        print(f"WhatsApp error={exc}")
    time.sleep(3)
    return ok


def run_once(cfg: dict):
    thresholds = cfg.get("thresholds", {})
    domain = cfg.get("amazon_domain", "amazon.eg")
    notif_cfg = cfg.get("notifications", {})
    cooldown_hours = int(notif_cfg.get("cooldown_hours", 12))
    max_wa = int(notif_cfg.get("max_whatsapp_per_run", 5))

    candidates = []
    blocked_by_captcha = False
    if cfg.get("scan_all_amazon_eg_departments", True):
        dept_items, blocked_by_captcha = scan_all_amazon_eg_departments()
        candidates.extend(dept_items)

    if blocked_by_captcha or len(candidates) < 5:
        print(f"[Guard] Aborting export overwrite (captcha={blocked_by_captcha}, items={len(candidates)}). Keeping existing deals_export.json.")
        return

    # Deduplicate first
    unique_candidates = []
    seen = set()
    for p in candidates:
        if p["id"] in seen or p["currentPrice"] <= 0:
            continue
        seen.add(p["id"])
        unique_candidates.append(p)

    # Enrich top 12 discounted candidates directly from Amazon product page for real seller & wasPrice
    enriched_count = 0
    for p in unique_candidates:
        if enriched_count >= 12:
            break
        if p["wasPrice"] > p["currentPrice"] * 1.10:
            details = enrich_product_page(p["id"])
            if details:
                p["sellerName"] = details["sellerName"]
                p["isAmazonOrFba"] = details["isAmazonOrFba"]
                p["sellerRating"] = details["sellerRating"]
                p["sellerReviews"] = details["sellerReviews"]
                if details["currentPrice"] > 0:
                    p["currentPrice"] = details["currentPrice"]
                if details["wasPrice"] > p["currentPrice"]:
                    p["wasPrice"] = details["wasPrice"]
            enriched_count += 1
            time.sleep(0.5)

    exported = []
    market_checks = 0
    wa_sent = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for product in unique_candidates:
        past_prices = get_price_history(product["id"])

        # Sanity check: ignore >5x abnormal parse jumps vs historical median unless verified
        if len(past_prices) >= 3:
            med = median(past_prices)
            if product["currentPrice"] > med * 5.0 or product["currentPrice"] < med * 0.10:
                details = enrich_product_page(product["id"])
                if details and details["currentPrice"] > 0:
                    product["currentPrice"] = details["currentPrice"]
                else:
                    print(f"[Guard] Skipping outlier price for {product['id']}: {product['currentPrice']} vs median {med}")
                    continue

        record_snapshot(product["id"], product["currentPrice"], product["wasPrice"])
        full_history = (past_prices + [product["currentPrice"]])[-30:]

        # Compute real Amazon historical average & min (never overwrite with competitor price)
        has_real_history = len(full_history) >= 3
        product["history"] = full_history
        product["avg90"] = round(sum(full_history) / len(full_history), 2)
        product["minHist"] = min(full_history)
        product["hasRealHistory"] = has_real_history
        product["timestamp"] = now_iso

        # Check Egyptian market only for discounted items or first 20 items
        has_discount = product["wasPrice"] > product["currentPrice"] * 1.10
        if has_discount or market_checks < 20:
            market_checks += 1
            eg_price, eg_source = fetch_egypt_market_min(product["name"], product["currentPrice"])
        else:
            eg_price, eg_source = None, "لم يُفحص"

        product["marketMin"] = eg_price
        product["competitorSource"] = eg_source

        verdict = evaluate_product(
            asin=product["id"],
            name=product["name"],
            current_price=product["currentPrice"],
            was_price=product["wasPrice"],
            history_prices=full_history,
            market_min_price=eg_price,
            category=str(product.get("category", "عام")),
            seller_name=product.get("sellerName", "غير محدد (صفحة بحث)"),
            seller_rating_pct=product.get("sellerRating", 0.0),
            seller_reviews=product.get("sellerReviews", 0),
            is_amazon_or_fba=product.get("isAmazonOrFba", False),
            glitch_drop_pct=thresholds.get("price_glitch_drop_pct", 45),
            real_deal_pct=thresholds.get("real_deal_min_pct", 10),
            fake_inflation_pct=thresholds.get("fake_list_inflation_pct", 20),
        )
        product["verdictType"] = verdict.verdict_type
        product["score"] = verdict.score
        product["realDiscountPct"] = verdict.real_discount_vs_avg_pct
        exported.append(product)

        if verdict.verdict_type in ("GLITCH", "REAL") and should_send_alert(
            product["id"], product["currentPrice"], verdict.verdict_type, cooldown_hours=cooldown_hours
        ):
            buy_url = f"https://www.{domain}/dp/{product['id']}"
            img_url = product.get("imageUrl", "")
            short_name = verdict.name[:85] + ("..." if len(verdict.name) > 85 else "")
            was_part = f" (بدلاً من {product['wasPrice']:,.0f} ج.م)" if product["wasPrice"] > product["currentPrice"] else ""
            mkt_part = f" | {eg_source}: {eg_price:,.0f} ج.م" if eg_price else ""
            plain_msg = (
                f"[{verdict.verdict_type}] {short_name}\n"
                f"السعر: {product['currentPrice']:,.0f} ج.م{was_part}{mkt_part}\n"
                f"الخصم: {verdict.real_discount_vs_avg_pct:.0f}% | {buy_url}"
            )
            sent_any = False
            if wa_sent < max_wa:
                if send_whatsapp_alert(cfg, plain_msg):
                    wa_sent += 1
                    sent_any = True
            tg_msg = (
                f"<b>{verdict.verdict_type}</b> | {verdict.name}\n"
                f"السعر: <b>{product['currentPrice']:,.0f} ج.م</b>{was_part}{mkt_part}\n"
                f"{verdict.reason}\n"
                f"<a href='{buy_url}'>شراء مباشر من أمازون</a>"
            )
            send_telegram_alert(cfg, tg_msg, image_url=img_url)
            if sent_any:
                record_alert(product["id"], product["currentPrice"], verdict.verdict_type)

    print(f"Scan complete: {len(exported)} unique products evaluated.")
    rank = {"GLITCH": 0, "REAL": 1, "FAKE": 2}
    exported.sort(key=lambda x: (rank.get(x.get("verdictType", "FAKE"), 2), -float(x.get("realDiscountPct", 0))))
    if len(exported) >= 5:
        EXPORT_PATH.write_text(
            json.dumps({"generatedAt": now_iso, "total": len(exported), "deals": exported}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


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
