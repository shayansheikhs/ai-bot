# 100% Free 24/7 Cloud Gold Signals & Paper Trading (No Credit Card Needed)

Is setup se **aapka PC/Laptop poori tarah band ho tab bhi**:
- Har **5 minute (Mon–Fri)** GitHub Cloud server par **`SCALPER_ONLY v4.1`** live scan chalega,
- Stateful **paper trading** (`1 max open/pending position`, `50%@TP1 + BE + 50%@TP2`) track hoti rahegi, aur
- Signal bante hi (aur TP1/TP2/SL par) seedha aapke **WhatsApp** par message aayega!

---

## Sirf 2-Minute Setup (Free CallMeBot + GitHub Secrets)

### Step 1: Free CallMeBot WhatsApp Key Lein
1. Apne mobile contacts mein CallMeBot number **`+34 644 71 81 99`** (ya callmebot.com par latest WhatsApp bot number) save karein.
2. WhatsApp par us number ko bhejein: `I allow callmebot to send me messages`
3. Reply mein jo **apikey** mile, wo note kar lein.

### Step 2: GitHub Repo Secrets Mein Add Karein
Apni GitHub repo **https://github.com/shayansheikhs/ai-bot** par jayein:
**Settings → Secrets and variables → Actions → New repository secret**:

- `WHATSAPP_PROVIDER` = `callmebot` (ya `meta` / `twilio`)
- `WHATSAPP_CALLMEBOT_PHONE` = apna number country code ke saath bina `+` ke (e.g. `923001234567`)
- `WHATSAPP_CALLMEBOT_APIKEY` = CallMeBot se mili key

*(Optional — agar Advisory Scenario A/B `TRIGGER_READY` alerts bhi chahiye to `WHATSAPP_NOTIFY_SCENARIOS` = `1` add karein.)*

### Step 3: 1-Click Test Chalayein
1. GitHub repo par **Actions** tab kholein → **24/7 Cloud Gold Scanner & Paper Trader (WhatsApp)** select karein.
2. **Run workflow** dabayein → `send_test_whatsapp` = **`true`** select karke run karein.
3. 30 second mein aapke WhatsApp par `[GOLD DESK CLOUD] Test WhatsApp alert verified...` aa jayega! Uske baad yeh Mon–Fri har 5 minute khud chalta rahega.

---

## Optional: Free HTTPS Web Dashboard (Render.com — No Card)
Agar browser mein phone se bhi dashboard dekhna ho:
1. https://render.com par GitHub se sign up karein (no card needed).
2. **New + → Blueprint** → `shayansheikhs/ai-bot` select karein (`render.yaml` khud detect hoga).
3. `GOLD_DESK_AUTH_USER` aur strong `>=8` char `GOLD_DESK_AUTH_PASS` set karke deploy karein.
4. Free tier ko awake rakhne ke liye https://cron-job.org par har 5 min `https://<your-app>.onrender.com/api/healthz` ping laga dein.
