"""Single campaign, local protected delivery ledger, no user identifiers in CI logs."""
import json, os, sqlite3, time
from pathlib import Path
from urllib.parse import urlparse, urljoin
import httpx
import admin_panel as admin
from billing_policy import PUBLIC_PLAN_CODES, plan_price, yalda_active
from i18n import normalize_language, tr

assert yalda_active(), "Campaign expired"
expected=[149000,249000,499000]
assert [plan_price(k) for k in PUBLIC_PLAN_CODES]==expected
for lang in ("fa","en","de"):
    for code,amount in zip(PUBLIC_PLAN_CODES,expected):
        assert tr(lang,"plan_"+code,price=amount)

with admin._db() as db:
    users=[str(r["telegram_id"]) for r in db.execute("SELECT telegram_id FROM users").fetchall()]
state=admin._controller_state()
languages=state.get("user_languages") or {}
optouts=set(str(x) for x in (state.get("marketing_opt_out") or []))
ids=sorted(set(x for x in users if x.isdigit() and int(x)>0)-optouts)
if not ids:
    print("YALDA_NO_ELIGIBLE_USERS")
    raise SystemExit(0)

# Check the actual intent API and the external checkout redirect; never submit a payment.
# A synthetic pending intent is removed afterward; no wallet credits are created.
probe_id="0"
intents=[]
try:
    stage="create_intent"
    with httpx.Client(timeout=20,follow_redirects=False) as client:
        for code,amount in zip(PUBLIC_PLAN_CODES,expected):
            stage="create_intent_"+code
            offer=admin.create_payment_intent(probe_id,code)
            token=offer["intent"]
            intents.append(token)
            stage="intent_api_"+code
            response=client.get("http://127.0.0.1:8109/api/billing/payment-intent",params={"intent":token})
            print("YALDA_INTENT_CHECK",code,response.status_code,flush=True)
            assert response.status_code==200 and response.json()["amount_toman"]==amount
        stage="gateway_redirect"
        response=client.get("https://pay.hamooncloud.ir/payments/beonmeet/start",params={"intent":intents[0]})
        # Follow only same-origin intermediary redirects; stop before loading the provider.
        for hop in range(4):
            assert response.status_code in (301,302,303,307,308), "No checkout redirect"
            target=urljoin(str(response.url),response.headers.get("location",""))
            location=urlparse(target)
            host=location.hostname or ""
            print("YALDA_GATEWAY_HOP",hop,response.status_code,host,flush=True)
            assert location.scheme=="https"
            if host=="zibal.ir" or host.endswith(".zibal.ir"):
                break
            assert host=="pay.hamooncloud.ir", "Unknown payment destination"
            response=client.get(target)
        else:
            raise AssertionError("No verified provider redirect")
except Exception as exc:
    print("YALDA_BROADCAST_NOT_SENT_CHECKOUT_UNVERIFIED",stage,type(exc).__name__,flush=True)
    raise SystemExit(2)
finally:
    with admin._db() as db:
        for token in intents:
            db.execute("DELETE FROM payment_intents WHERE intent=? AND telegram_id=? AND status='pending'",(token,probe_id))

messages={
"fa": "🍉✨ یلدا با BeOnMeet شیرین‌تره!\n\nبه مناسبت شب یلدا، تمام بسته‌های ضبط جلسات گوگل میت با ۵۰٪ تخفیف 🎁\n\n🎬 ۲ ساعت ضبط: ۱۴۹٬۰۰۰ تومان\n🎬 ۶ ساعت ضبط: ۲۴۹٬۰۰۰ تومان\n🎬 ۱۵ ساعت ضبط: ۴۹۹٬۰۰۰ تومان\n\n♾ اعتبار بدون تاریخ انقضا\n📲 تحویل فایل ضبط‌شده در تلگرام\n\n⏳ فقط تا پایان ۵ دی!\nاز بخش «شارژ ساعت ضبط» یا /credits استفاده کن.\n\nیلداتون مبارک 🍉❤️\nتیم BeOnMeet",
"en": "🍉✨ Happy Yalda from BeOnMeet!\n\nEnjoy 50% off all Google Meet recording credit packs. 🎁\n\n🎬 2 hours: 149,000 toman\n🎬 6 hours: 249,000 toman\n🎬 15 hours: 499,000 toman\n\n♾ Credits never expire.\n📲 Recordings delivered in Telegram.\n\nOffer ends 26 December, midnight Iran time. Open /credits to top up. ❤️",
"de": "🍉✨ Frohe Yalda-Nacht von BeOnMeet!\n\n50 % Rabatt auf alle Google-Meet-Aufnahmeguthaben. 🎁\n\n🎬 2 Stunden: 149.000 Toman\n🎬 6 Stunden: 249.000 Toman\n🎬 15 Stunden: 499.000 Toman\n\n♾ Guthaben verfällt nicht.\n📲 Aufnahmen direkt in Telegram.\n\nBis einschließlich 26. Dezember (iranische Zeit). Aufladen über /credits. ❤️"
}
os.umask(0o077)
ledger=sqlite3.connect("/opt/beonmeet/data/yalda-2026-delivery.sqlite3")
ledger.execute("CREATE TABLE IF NOT EXISTS deliveries (chat TEXT PRIMARY KEY, outcome TEXT NOT NULL)")
ledger.commit()
counts={"sent":0,"blocked":0,"failed":0,"skipped":0}
url=os.environ.get("TELEGRAM_API_BASE","https://api.telegram.org").rstrip("/")+"/bot"+os.environ["TELEGRAM_BOT_TOKEN"]+"/sendMessage"
with httpx.Client(timeout=15) as client:
    for chat in ids:
        if not yalda_active(): break
        if ledger.execute("SELECT 1 FROM deliveries WHERE chat=?",(chat,)).fetchone():
            counts["skipped"]+=1
            continue
        ledger.execute("INSERT INTO deliveries VALUES (?,?)",(chat,"attempted"))
        ledger.commit()
        outcome="failed"
        try:
            for attempt in range(3):
                r=client.post(url,json={"chat_id":chat,"text":messages[normalize_language(languages.get(chat))]})
                if r.status_code==429:
                    time.sleep(min(60,int(r.json().get("parameters",{}).get("retry_after",1))+1))
                    continue
                outcome="sent" if r.status_code==200 and r.json().get("ok") else "blocked" if r.status_code in (400,403) else "failed"
                break
        except Exception:
            pass
        ledger.execute("UPDATE deliveries SET outcome=? WHERE chat=?",(outcome,chat))
        ledger.commit()
        counts[outcome]+=1
        time.sleep(0.1)
print("YALDA_BROADCAST_TOTALS",json.dumps({"eligible":len(ids),**counts}),flush=True)
