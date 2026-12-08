# Gold MT5 Signal Desk — Step by Step (Windows)

## Kya hai?
MEXC wale desk ka gold version. MT5 se live XAUUSD data leta hai, 4 agents (Session/News, USD gate, SMC structure, Risk) se guzar kar sirf tab signal deta hai jab saari shartein poori hon. **Sirf signal deta hai, khud trade nahi kholta.**

## Zaroori baat
Python ka `MetaTrader5` package **sirf Windows** par chalta hai aur MT5 terminal khula + login hona chahiye. Mac/Linux par `--demo` mode se sirf test hota hai.

## Step 1 — Broker aur MT5
1. Koi broker chunein jo MT5 deta ho (Exness, IC Markets, XM, Pepperstone...). **Pehle DEMO account** banayein.
2. Broker ka MT5 terminal Windows PC par install karein, demo account se login karein.
3. Market Watch (Ctrl+M) mein gold dhoondein: right-click → Symbols → Metals. Naam note karein (XAUUSD / XAUUSDm / GOLD...).
4. Gold ka chart kholein, M15, H1, H4 teeno par peeche scroll karein taake history download ho jaye (kam az kam 300 candles).
5. MT5: Tools → Options → Expert Advisors → "Allow algorithmic trading" ON.

## Step 2 — Python
1. python.org se Python 3.10+ (64-bit) install karein, "Add to PATH" tick karein.
2. Is folder ko `C:\gold_desk` mein rakhein. Command Prompt:
```
cd C:\gold_desk
pip install MetaTrader5
```

## Step 3 — Connection check
MT5 khula rakh kar, **market khula ho** (Mon–Fri) to:
```
python check_mt5.py
```
Yeh dikhata hai: gold symbol, account, lot specs, tick, "Broker UTC offset", aur H4/H1/M15 candles. Agar candles kam hon to Step 1.4 dobara.
`Broker UTC offset` ka number `gold_config.py` mein `BROKER_UTC_OFFSET_HOURS` mein likh dein (stale-tick check sahi chalega).

Agar terminal auto-connect na ho to login env vars set karein:
```
set MT5_LOGIN=12345678
set MT5_PASSWORD=aapka_password
set MT5_SERVER=BrokerName-Demo
```

## Step 4 — Config
`gold_config.py` kholein:
- `SYMBOL` : gold ka exact naam (None = khud dhoondega)
- `MAX_RISK_USD`, `MAX_RISK_PCT_OF_BALANCE` : ek trade ka max nuksan
- Sessions, spread limit, TP/SL multipliers

**Risk ki haqeeqat:** gold par 1H ATR ka 1.5x SL aksar $6–$15 hota hai. 0.01 lot par yeh ≈ $6–$15 risk hai. $100 ke account par tool saaf likh kar signal **block** karega ("chhote lot par bhi risk zyada"). 2% risk ke liye taqreeban $500+ balance ya cent account (XAUUSDc) chahiye. Risk limit barha kar tool ko "chalne" par majboor na karein.

## Step 5 — News calendar (har hafte, 2 minute)
`calendar.json` mein is hafte ki high-impact news (NFP, CPI, FOMC, Fed speeches) UTC time mein likhein, phir `last_verified` mein aaj ki date likhein (`"2026-10-15"`). Calendar khali ya 7 din se purani ho to tool news ko BLOCK maanta hai (fail closed). Pehle run par isi liye signal nahi aayega jab tak yeh na bharein.

## Step 6 — Pehle demo mode test
```
python gold_scanner.py --demo --scenario bull_setup --once
python test_gold_desk.py   (ya: pip install pytest && pytest)
```

## Step 7 — Live scan
```
python gold_scanner.py
```
Har 60 sec BUY aur SELL dono check hote hain. Signal aaye to Entry/SL/TP1/TP2/Lot print hota hai aur `signals_log.csv` mein save. Wahi setup dubara nahi aata. Roz max 3 signals, signals ke beech 60 min cooldown.

## Step 8 — Telegram alert (optional)
@BotFather se bot banayein, token lein; bot ko message bhej kar chat id lein.
```
set TELEGRAM_TOKEN=...
set TELEGRAM_CHAT_ID=...
```

## Signal kaise banta hai (sab zaroori)
1. **Agent 1:** killzone (London 07:00–10:30, NY 12:30–16:00 UTC), weekend/rollover nahi, news ±30 min nahi.
2. **Agent 2 (optional):** USD index gold ke khilaf nahi (`USE_USD_GATE=True`, broker mein USDX symbol ho).
3. **Agent 3:** 4H trend (EMA50/200) side ke mutabiq; 1H range mein BUY discount (<40%) / SELL premium (>60%); 15m liquidity sweep + reclaim, phir MSS; RVOL ≥ 1.2.
4. **Agent 4:** ATR SL, lot broker specs se, spread ≤ $0.60, tick fresh, margin ≤ 30%, net R:R ≥ 2.
Grade A+ = deep discount/premium + RVOL ≥ 1.5 + killzone.

## Trade kaise lein (manual)
Signal aane par MT5 mein order khud lagayein. TP1 par 50% band, SL entry par. Pehle kam az kam 2–4 hafte demo.

## Hadood (sach)
- MT5 mein `tick_volume` hota hai (real volume nahi), RVOL andaza hai.
- Strategy ka backtest/forward-test nahi hua. Isay "signal filter" samjhein, profit ki zamanat nahi.
- Logic synthetic data par test hua; asli MT5 connection aap ke Windows PC par pehli dafa chalega, isliye Step 3 zaroor karein.
- Yeh financial advice nahi. Leverage par gold mein account tezi se khatam ho sakta hai.
