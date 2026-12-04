# رادار صفقات أمازون مصر (Amazon Deal & Price Glitch Monitor)

## التشغيل التلقائي على GitHub Pages و GitHub Actions
1. ارفع جميع الملفات (بما فيها `index.html` و `.github/workflows/monitor.yml`) إلى مستودع GitHub.
2. فعّل GitHub Pages من `Settings > Pages` على فرع `main` والمجلد `/ (root)`.
3. فعّل CallMeBot على واتساب: https://www.callmebot.com/blog/free-api-whatsapp-messages/
4. أضف المفاتيح في `Settings > Secrets and variables > Actions`:
   - `WHATSAPP_PHONE` (رقم الموبايل بصيغة دولية مثل `2010...`)
   - `WHATSAPP_APIKEY` (مفتاح CallMeBot)
   - (اختياري) `TELEGRAM_BOT_TOKEN` و `TELEGRAM_CHAT_ID`
5. لتشغيل الفحص كل 5 أو 15 دقيقة بانتظام، اربط `workflow_dispatch` عبر `cron-job.org`.

## التشغيل المحلي (اختياري)
1. `pip install -r requirements.txt`
2. `python monitor.py --once`
3. افتح `index.html` أو استورد `deals_export.json` من داخل الصفحة.
