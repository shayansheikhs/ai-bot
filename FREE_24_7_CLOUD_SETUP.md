# 100% Free 24/7 Cloud Gold Signals & Paper Trading (No Credit Card Needed)

Is setup se **aapka PC/Laptop poori tarah band ho tab bhi**:
- Har **5 minute (Mon–Fri)** GitHub Cloud server par **`SCALPER_ONLY v4.1`** live scan chalega,
- Stateful **paper trading** (`1 max open/pending position`, 18-month OOS proven **`PARTIAL_BE_V4`**: `55% @ 1.0R`, `BE @ 0.9R (+$0.30)`, `45% @ 2.2R`) track hoti rahegi, aur
- Signal bante hi (aur BE/TP1/TP2/SL par) seedha aapke **Gmail Email** (aur optional **WhatsApp**) par alert aayega!

*(Note: Local PC par chalne wala Ollama UI AI sirf tab chalta hai jab aapka PC ON ho; lekin 24/7 Cloud Scanner aur paper trading is ke baghair independently 24/7 chalti rehti hai.)*

---

## Method 1: Free Gmail Email Alerts (Sabse Asaan — Sirf 2 Minute)

### Step 1: Gmail App Password Banayein
1. Apne Google Account par jayein: **https://myaccount.google.com/security**
2. **2-Step Verification** ON karein (agar pehle se ON hai to seedha Step 3 par jayein).
3. Search bar me **App passwords** kholein (ya https://myaccount.google.com/apppasswords).
4. Naam likhein `Gold Bot` aur **Create** dabayein — Google aapko **16-letter App Password** dega (jaise `abcd efgh ijkl mnop`).

### Step 2: GitHub Repo Secrets Mein Sirf 3 Keys Add Karein
Apni GitHub repo **https://github.com/shayansheikhs/ai-bot** par jayein:
**Settings → Secrets and variables → Actions → New repository secret**:

- `SMTP_USER` = aapka apna Gmail address (jisse email bhejna hai)
- `SMTP_APP_PASSWORD` = Step 1 me mila 16-letter App Password
- `EMAIL_TO` = jis email par alerts chahiye (multiple emails ke liye comma se separate karein; agar blank chhodein to `SMTP_USER` par hi jayegi)

*(Optional: agar Advisory Scenario A/B `TRIGGER_READY` alerts bhi email par chahiye to `EMAIL_NOTIFY_SCENARIOS` = `1` add karein. Agar purana `1.5R` TP chahiye to `CLOUD_EXIT_POLICY` = `PROD_FORWARD_50_15R` set karein, warna default proven `PARTIAL_BE_V4` chalega.)*

### Step 3: 1-Click Test Chalayein
1. GitHub repo par **Actions** tab kholein → **24/7 Cloud Gold Scanner & Paper Trader (Email + WhatsApp)** select karein.
2. **Run workflow** dabayein → `send_test_alerts` = **`true`** select karke run karein.
3. 30 second mein aapke Gmail inbox mein `[GOLD DESK CLOUD TEST] 24/7 Email Alerts Verified` email aa jayegi!

---

## Method 2: Optional Free WhatsApp Alerts (CallMeBot)
1. CallMeBot number **`+34 644 71 81 99`** par WhatsApp karein: `I allow callmebot to send me messages`
2. GitHub Secrets me add karein:
   - `WHATSAPP_PROVIDER` = `callmebot`
   - `WHATSAPP_CALLMEBOT_PHONE` = apna number bina `+` ke (e.g. `923001234567`)
   - `WHATSAPP_CALLMEBOT_APIKEY` = CallMeBot se mili key

---

## Optional: Free HTTPS Web Dashboard (Render.com — No Card)
Agar browser mein phone se bhi live chart dekhna ho:
1. https://render.com par GitHub se sign up karein (no card needed).
2. **New + → Blueprint** → `shayansheikhs/ai-bot` select karein (`render.yaml` khud detect hoga).
3. `GOLD_DESK_AUTH_USER` aur strong `>=8` char `GOLD_DESK_AUTH_PASS` set karke deploy karein.
4. Free tier ko awake rakhne ke liye https://cron-job.org par har 5 min `https://<your-app>.onrender.com/api/healthz` ping laga dein.
