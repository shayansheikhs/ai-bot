# 100% Free 24/7 Cloud Gold Signals & Paper Trading (No Credit Card Needed)

Is setup se **aapka PC/Laptop poori tarah band ho tab bhi**:
- Continuous **20-second Biquote live scan** chalega (zero missed signals!),
- Stateful **paper trading** (`1 max open/pending position`, 18-month OOS proven **`PARTIAL_BE_V4`**: `55% @ 1.0R`, `BE @ 0.9R (+$0.30)`, `45% @ 2.2R`) track hoti rahegi, aur
- Signal bante hi (aur BE/TP1/TP2/SL par) seedha aapke **Gmail Email** (aur optional **WhatsApp**) par alert aayega!

*(Note: Local PC par chalne wala Ollama UI AI sirf tab chalta hai jab aapka PC ON ho; lekin 24/7 Cloud Scanner aur paper trading is ke baghair independently 24/7 chalti rehti hai.)*

---

## Method 1 (RECOMMENDED — Zero Missed Signals): Render.com Free Server + cron-job.org (3 Minute, No Card)

GitHub Actions ka free `*/5` cron high load par 6–13 ghante skip kar sakta hai. Is ke bajaye **Render.com Free Web Service** par live server lagayein aur **`cron-job.org`** se har 5 minute `/api/healthz` ping karwayein — server **24/7 AWAKE** rahega!

### Step 1: Render.com Par Free Blueprint Deploy Karein
1. **https://render.com** par GitHub se sign up karein *(credit card ki zaroorat nahi)*.
2. **New + → Blueprint** click karein → apni repo **`shayansheikhs/ai-bot`** select karein (`render.yaml` khud detect hoga).
3. Render sirf yeh **5 fields** maangega — fill karein aur **Deploy Blueprint** dabayein:
   - `GOLD_DESK_AUTH_USER`: apna dashboard username (e.g. `shayan`)
   - `GOLD_DESK_AUTH_PASS`: strong password (kam az kam 8 characters)
   - `SMTP_USER`: aapka Gmail (e.g. `shayanshaikh530@gmail.com`)
   - `SMTP_APP_PASSWORD`: aapka Google 16-letter App Password
   - `EMAIL_TO`: `daisywillaim830@gmail.com` *(exact spelling check karke)*

### Step 2: Live Check Karein (`/api/healthz`)
Deploy green hone ke baad Render aapko aapka URL dega (e.g. `https://gold-quant-desk.onrender.com`). Browser me yeh kholein:
- `https://<your-app>.onrender.com/api/healthz`
- Usme `"ok": true`, `"email_configured": true`, `"cloud_paper_enabled": true`, `"exit_policy": "PARTIAL_BE_V4"` dikhna chahiye.

### Step 3: 24/7 AWAKE Ping (`cron-job.org` — Free, No Card)
1. **https://cron-job.org** par free account banayein.
2. **Create cronjob** click karein:
   - **Title:** `Gold Desk Keep Alive`
   - **URL:** `https://<your-app>.onrender.com/api/healthz`
   - **Execution schedule:** **Every 5 minutes**
3. **Create** dabayein — ab Render server kabhi 15-min idle sleep me nahi jayega, PC band hone par bhi har 20 second scan karega, aur har signal par email foran aayegi!

*(Phone/browser me dashboard dekhna ho to `https://<your-app>.onrender.com` khol kar apna `GOLD_DESK_AUTH_USER` / `GOLD_DESK_AUTH_PASS` daalein.)*

---

## Method 2 (Secondary Backup): GitHub Actions Workflow
Repo me [.github/workflows/live_whatsapp_scanner.yml](.github/workflows/live_whatsapp_scanner.yml) bhi backup ke liye maujood hai (`SMTP_USER`, `SMTP_APP_PASSWORD`, `EMAIL_TO` GitHub Secrets me). Lekin GitHub Actions ke scheduled runs free tier par delay/drop ho sakte hain — 24/7 zero-miss reliability ke liye **Method 1 (Render + cron-job.org)** use karein.

---

## Optional: Free WhatsApp Alerts (CallMeBot)
Agar email ke saath WhatsApp bhi chahiye to:
1. CallMeBot number **`+34 644 71 81 99`** par WhatsApp karein: `I allow callmebot to send me messages`
2. Render Environment variables me add karein:
   - `WHATSAPP_CALLMEBOT_PHONE` = apna number bina `+` ke (e.g. `923001234567`)
   - `WHATSAPP_CALLMEBOT_APIKEY` = CallMeBot se mili key
