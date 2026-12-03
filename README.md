# Amazon Deal & Price Glitch Monitor

## التشغيل السريع
1. ثبّت المتطلبات:
   `pip install -r requirements.txt`
2. عدّل `config.json` (أو صدّره مباشرة من لوحة التحكم `amazon_deal_radar.html`) وضع مفتاح Keepa API وتوكن تيليجرام.
3. شغّل المراقبة:
   `python monitor.py`
4. استورد ملف `deals_export.json` الناتج داخل لوحة `amazon_deal_radar.html` لعرض التحليلات والرسوم البيانية.
