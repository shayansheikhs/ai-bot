# Gold Quant Desk v4.1 — 24/7 Linux Cloud VPS & WhatsApp Setup Guide

Yeh guide aapko **PC/Laptop band hone ke baad bhi 24/7 Gold Desk (`:5045`) + Live Scanner + WhatsApp Alerts** Linux VPS par chalane ka poora tareeqa batati hai (`SCALPER_ONLY v4.1` preserved, `AUTO_EXEC_ALLOW_REAL_ACCOUNT = False`).

---

## Step 1: Linux VPS Lein (Minimum Specs)
- **Recommended Specs:** Ubuntu 22.04 LTS ya 24.04 LTS · **`1–2 vCPU / 1–2 GB RAM`** · 20 GB SSD
- **Providers:** Oracle Cloud Always Free ARM / Hetzner CX22 (~$4/mo) / DigitalOcean / Contabo

---

## Step 2: WhatsApp Credentials Ready Karein (3 Options — Koyi Ek Choose Karein)

### Option A: CallMeBot (Free Personal WhatsApp — 2 Min Setup, Recommended)
1. Apne mobile se phone number **`+34 644 71 81 99`** (ya CallMeBot ka latest official number https://www.callmebot.com/blog/free-api-whatsapp-messages/ se check karein) contacts mein save karein.
2. Us number par WhatsApp message bhejein: `I allow callmebot to send me messages`
3. Reply mein aapko **APIKey** mil jayega (e.g. `123456`).
4. `.env` mein lagayein:
   ```env
   WHATSAPP_PROVIDER=callmebot
   WHATSAPP_CALLMEBOT_PHONE=923001234567
   WHATSAPP_CALLMEBOT_APIKEY=your_apikey_here
   ```

### Option B: Meta WhatsApp Cloud API (Official)
```env
WHATSAPP_PROVIDER=meta
WHATSAPP_META_TOKEN=EAA...
WHATSAPP_META_PHONE_NUMBER_ID=123456789012345
WHATSAPP_TO_PHONE=923001234567
```

### Option C: Twilio WhatsApp API
```env
WHATSAPP_PROVIDER=twilio
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_WHATSAPP_FROM=whatsapp:+14155238886
TWILIO_WHATSAPP_TO=whatsapp:+923001234567
```

*(Optional: Agar aap chahein ke **Advisory Scenario A/B** jab `TRIGGER_READY` ho to uska bhi WhatsApp message aaye, to `WHATSAPP_NOTIFY_SCENARIOS=1` set karein — warna sirf frozen `v4.1` signals/outcomes/alerts aayenge.)*

---

## Step 3: Project Upload & One-Command VPS Install
Apne local PC se validated ZIP ya folder VPS par bhejein:
```bash
scp Gold-Desk-Independent-UI-Audit-Patch-Validated.zip root@YOUR_VPS_IP:/root/
```
Phir VPS par SSH karke chalayein:
```bash
ssh root@YOUR_VPS_IP
mkdir -p /root/gold-bot && cd /root/gold-bot
unzip /root/Gold-Desk-Independent-UI-Audit-Patch-Validated.zip
sudo bash deploy/linux_vps/setup_vps.sh
```

---

## Step 4: Security & WhatsApp Keys Set Karein
`/opt/gold-desk/gold-fix/.env` edit karein:
```bash
sudo nano /opt/gold-desk/gold-fix/.env
```
Kam az kam yeh fields set karein:
```env
GOLD_DESK_SOURCE=biquote
GOLD_DESK_HOST=127.0.0.1
GOLD_DESK_PORT=5045
GOLD_DESK_AUTH_USER=shayan
GOLD_DESK_AUTH_PASS=ChangeThisStrongPassword123
WHATSAPP_PROVIDER=auto
```
Services restart aur WhatsApp test karein:
```bash
sudo systemctl restart gold-desk gold-scanner
sudo -u goldbot /opt/gold-desk/.venv/bin/python /opt/gold-desk/gold-fix/alerts_whatsapp.py --test
```

---

## Step 5: Dashboard Access Secure Karein (2 Safe Tareeqe)
**Kabhi bhi `5045` bina HTTPS/password ke public internet par mat kholein.** (`gold_ui_server.py` khud non-loopback bind block kar deta hai jab tak `>= 8` char Basic Auth password set na ho.)

1. **Private VPN Access (Sabse Safe — No Domain Needed):**
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   sudo tailscale serve --bg 5045
   ```
   Apne mobile/PC par Tailscale install karke private HTTPS URL se dashboard kholein.

2. **Public Domain + HTTPS (Caddy Reverse Proxy):**
   - Domain DNS (`gold.yourdomain.com`) -> `YOUR_VPS_IP` point karein.
   - `sudo apt install -y caddy`, `/etc/caddy/Caddyfile` mein `deploy/linux_vps/Caddyfile` copy karein, aur `sudo systemctl reload caddy` chalayein.

---

## Useful 24/7 Monitoring Commands
- Live logs dekhein: `sudo journalctl -u gold-desk -f`
- Scanner logs dekhein: `sudo journalctl -u gold-scanner -f`
- Service status check: `sudo systemctl status gold-desk gold-scanner`
- Health endpoint check: `curl -s http://127.0.0.1:5045/api/healthz`
