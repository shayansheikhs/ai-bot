# Gold Desk v7.6 – Audit Fixes (Roman Urdu)

Baqi behaviour wahi hai. Har fix ki file aur tabdeeli:

## CRITICAL
1. **Double order band** – `gold_ui_server.py`: naya `_exec_lock`. Manual `/api/execute_trade` aur Auto-Trader dono mein validate + order_send ek hi lock ke andar. Doosri request (double-click) ko 409 milta hai. Auto-Trader setup key ko order bhejne se PEHLE mark karta hai, isliye timeout/exception par wahi setup dobara fire nahi hota (failed auto setup bhi dobara try nahi hota).
2. **Partial fill / timeout** – `mt5_client.py`: `_send_ok()` ab `DONE` aur `DONE_PARTIAL` (pending ke liye `PLACED` bhi) ko success maanta hai; result mein asli `volume` aur `partial` flag. Timeout ya jawab na aaye to `_find_recent_position()` broker par check karta hai ke position lag chuki ya nahi (dobara entry nahi). Journal mein asli filled lot likha jata hai.

## HIGH
3. **Broker UTC offset** – `mt5_client.py`: market band par start ho to offset ab `0` nahi maana jata; `broker_offset_known=False` aur `get_tick()` `age_sec=None` deta hai, yani Agent 4 trading band (fail closed). `refresh_broker_offset()` har `OFFSET_REFRESH_SEC` (600s) fresh tick se offset dobara nikalta hai (DST change bhi). Config: `REQUIRE_BROKER_OFFSET`, `OFFSET_REFRESH_SEC`.
4. **Stops level / volume step** – `mt5_client.py`: `normalize_volume()` aur `min_stop_distance()` (stops/freeze level + `STOPS_LEVEL_BUFFER_USD`). Market, limit, partial close aur SL modify sab order bhejne se pehle check karte hain. SL modify stops level ke andar ho to broker ko bheja hi nahi jata (`stops_too_close`). `gold_ui_server.py`: manual lot bhi `volume_step` par round.
5. **Off-killzone = Asian bug** – `agent_4_quant_risk.py`: `is_asian` ab sirf `session_name == "ASIAN"`. (Note: bug sirf `ASIAN_MODE_SNIPER_ONLY=True` par asar karta tha; aapke config mein yeh `False` hai.)
6. **Limit order expiry/filling** – `mt5_client.py`: broker `expiration_mode` SPECIFIED support na kare to GTC order + desk khud `cancel_expired_pending()` se expiry par cancel karta hai. Filling reject (10030) par IOC/FOK retry.

## MEDIUM
7. **Risk equity par** – `agent_4_quant_risk.py`: lot ab `min(balance, equity)` par (config `RISK_ON_MIN_BALANCE_EQUITY`).
8. **Sniper lot** – `agent_4_quant_risk.py`: plan SNIPER_5M ho to sniper lot wahi adjusted SL distance use karta hai jo order par lagta hai.
11. **Daily loss limit** – `gold_config.py`: `MAX_DAILY_LOSS_USD` 60 se 30 (= 3 x MAX_RISK_USD $10). Purana test (`test_fixes.py`) double-count check ke liye 60 set karta hai.
12. **Outcome label** – `gold_coordinator.py`: BE off ho aur TP1 ke baad SL lage to `WIN_TP1_SL` (pehle ghalat `WIN_TP1_BE`). `lesson_learning.py` R_MAP mein add.

## LOW
14. **BE spread buffer** – `gold_ui_server.py`: naya `breakeven_sl()`. BE SL = entry ± spread x `BE_LOCK_SPREAD_MULT` (1.0) + `BE_LOCK_EXTRA_USD` (0). Ab BE exit par spread ka nuqsan nahi.
15. **Close retry** – `mt5_client.py` `close_position()`: sirf filling reject (10030) par retry; error message mein retcode.

## Tests / Backtest
- Naya `test_v76_audit_fixes.py` (fake MT5 ke saath, Linux par chalta hai): 15 tests. Kul 77 tests pass.
- `replay_backtest.py`: SL analysis ke liye naye profiles `no_offsession`, `be15`, `noff_be15`, `noff_htf` (default config nahi badla).

---

# v7.7 – Signal Diagnostics Journal (har signal ka poora log)

Trading decision, killzone ya koi config **nahi badla** – yeh sirf logging hai. Log fail ho jaye (disk full, file lock) to bhi trading chalti rehti hai.

## Kya save hota hai
- `logs/signal_diagnostics.csv` – Excel mein kholein. Har setup (sweep mila) ki **ek row per state** (APPROVED / WAIT / BLOCKED), phir EXECUTION row (manual/auto, ticket, fill price, slippage, ya REJECTED/EXEC_FAILED error) aur aakhir mein OUTCOME row.
- `logs/signal_diagnostics.jsonl` – wahi events + Agent 1-4 aur lessons guard ki poori detail (JSON).
- `logs/diag_tracking.json` – jo signals abhi outcome ke liye track ho rahe hain.

**Columns:** signal_id, UTC/PKT/broker time, broker offset (aur maloom tha ya nahi), session/killzone, din, BUY/SELL, grade, plan/order type, sweep candle time + kitne minute purana (staleness), entry/SL/TP1/TP2, SL $ aur ATR(H1/M5) mein, spread, 4H trend + aligned, D1 bias + aligned, 1H range %, premium/discount ok, major liquidity, har agent ka pass/reason, net R:R, lessons block/warn, block ki wajah, lot, risk $, balance/equity, executed, ticket, fill, slippage.

**Outcome:** har scan par M5 candles se check – SL pehle ya TP1 (same candle = SL). Blocked/wait signals ka bhi **virtual** outcome (kya filter ne sahi roka?). Result, exit price, R, MFE/MAE (R), minutes to exit, aur **SL ke baad price TP tak gayi ya nahi**. `outcome_basis` = `virtual` ya `price_sim_executed` (executed trade ka bhi price-based hisaab; asli broker close price nahi).

## Report kaise chalayein
```
python signal_report.py              # saara log
python signal_report.py --days 7     # sirf pichle 7 din
python signal_report.py --file logs\signal_diagnostics.csv
```
Report dikhata hai: WIN/SL rate session, BUY/SELL, 4H aligned, D1 aligned, staleness, SL/ATR, din, plan type ke hisaab se; blocked signals ki virtual performance; sab se zyada aane wali block wajah; aur approved signals ke warning signs (counter-trend, stale, tight SL, killzone ke bahar, SL ke baad TP, 15 min mein SL, offset unknown). Avg slippage bhi.

UI/API: `http://127.0.0.1:5050/api/diagnostics` par recent rows (JSON).

## Config (`gold_config.py`)
`SIGNAL_DIAG_ENABLED`, `SIGNAL_DIAG_DIR`, `SIGNAL_DIAG_MAX_MB` (5 MB par rotate), `SIGNAL_DIAG_BACKUPS` (3), `SIGNAL_DIAG_TRACK_HOURS` (24), `SIGNAL_DIAG_M5_BARS` (600), `SIGNAL_DIAG_MAX_TRACKED` (300), `SIGNAL_DIAG_UI_ROWS` (30).

## Files
Naye: `signal_diagnostics.py`, `signal_report.py`, `conftest.py` (tests asli logs/ mein na likhein), `test_v77_diagnostics.py` (9 tests). Hooks: `gold_coordinator.py` (har audit ke baad log), `gold_ui_server.py` (manual/auto execution, rejection, outcome update, `/api/diagnostics`), `replay_backtest.py` (backtest mein log band).
Note: din (dow) UTC ke hisaab se hai; PKT time alag column mein hai.

---

# v7.8 – SMC Chart UI fix (move/zoom par kharab hona)

**Masla kya tha (`web/smc_chart.js`):**
- Overlay canvas (zones, BOS/CHoCH lines, labels) sirf time-scroll event par dobara banta tha. Price axis drag / vertical zoom / autoscale par boxes candles se hat jate the.
- Candle ki x position `timeToCoordinate` se – screen se bahar candle par `null`, isliye OB/FVG box left edge (x=0) se shuru ho jata tha (ghalat span).
- Har scan par `setData()` – view reset/jump; canvas DPR ke baghair (blurry), time/price axis ke upar bhi draw.
- Saare BOS/CHoCH/swing/sweep markers, har zone right edge tak, aur 15+ price lines right axis par – clutter.

**Kya badla:**
- Har frame "view signature" (logical range + price mapping + size) check; badle to `requestAnimationFrame` mein redraw. Time/price pan, zoom, axis drag, resize sab par sync.
- X position logical index se (`logicalToCoordinate`) – off-screen bhi sahi. Canvas DPR-sharp, sirf candle pane mein clip.
- Scan refresh: naye candles `series.update()` se; window slide ho to range shift karke restore. User ka zoom/scroll wahi rehta hai (sirf pehli load / TF change par default view).
- Declutter: sirf aakhri 6 structures, 4 active FVG/OB, 12 swing dots, 3 sweeps. Zone mitigation candle par khatam (`smc_chart.py` ab `t2` bhejta hai), warna right edge tak. Labels chhote, background ke saath, collision avoid; zyada zoom-out par structure labels hide. Ek candle par ek marker.
- Right axis par sirf Entry / SL / TP1 / TP2 (approved plan, warna pehla plan). Baaki levels (PDH/PDL/Asian/OTE/POC...) chart par halki line + chhota left label.
- Indicators mein naye toggles: "Structure labels", "Mitigated zones".

---

# v7.9 – Real-time candle (chart live chalta hai)

- Naya halka endpoint `GET /api/live_bar?tf=15m` (`gold_ui_server.py` → `smc_chart.live_bar()`): abhi bann rahi candle + bid/ask. **scan_lock nahi leta**, isliye scan chal raha ho tab bhi foran jawab.
  - MT5: `MT5Source.get_forming_bar()` = `copy_rates_from_pos(symbol, tf, 0, 1)` + latest tick; time se broker offset minus (chart ke baqi candles jaisa UTC). Close = bid.
  - Web feed: tick se har TF ki candle banti hai (open/high/low/close). Demo: sirf chart ke liye halka synthetic movement.
- `mt5_client.py`: `MT5_LOCK` + `_LockedMT5` wrapper – har MetaTrader5 call ek lock ke andar (scan thread aur HTTP threads saath call na karein).
- `web/smc_chart.js`: har `LIVE_BAR_POLL_MS` (1000 ms, `gold_config.py`) par aakhri candle `series.update()` – full reload nahi, zoom/scroll wahi. Naya bar shuru ho to ek dafa SMC overlays reload. Tab chhupa / chart band ho to polling ruk jati hai. Right axis par live **Bid** line.
- Trading logic mein koi tabdeeli nahi. Naya test: `test_v79_live_bar.py`.

---

# v8.0 – Indicators ki jaanch (Dukascopy asli data par verify)

**Sahi paaye gaye (asli XAUUSD data par haath se check):** swings (fractal, 2 candle baad confirm – repaint nahi), BOS/CHoCH (sahi candle ka close, sahi direction), FVG (3-candle gap, poora bharne par mitigated), Asian H/L (00:00-06:00 UTC), killzones.

**Ghalat the – theek kiye:**
1. **PDH/PDL / Prev Asian** – `agent_3_smc_structure.py` `get_major_liquidity_levels()`: pehle "aaj se pehle ki aakhri 96 candles" leta tha; Monday ko Sunday ka 1-2 ghante ka tukra + Friday ka hissa mil jata tha. Ab pichle trading din (Mon-Fri) ki poori range. (Yeh signal ke "major liquidity" tag par bhi asar karta hai – bug fix.)
2. **Order Block box** – `smc_chart.py` `find_obs()`: box BOS/CHoCH break candle se shuru hota tha, asli OB candle se nahi; aur OB kabhi break ke BAAD wali candle ban jati thi. Ab OB sirf break se pehle (`max_idx`), box OB candle se. `agent_3.find_order_block()` mein naya optional `max_idx` + `ob_idx` (desk ka default behaviour wahi).
3. **Breaker/Mitigation** – `smc_extras.py`: fail sirf break ke baad gina jata hai.
4. **Chart OTE** – `smc_extras.py`: 0.62/0.79 ki jagah 0.618/0.786 (agent jaisa).
5. **Dukascopy flat candles** – `replay_backtest.py` loader + `download_dukascopy.*` (`-fl false`): weekend/band market ki volume-0 flat candles (Sunday 00:00-22:00 poora din!) data mein thin. Ab skip. Note: pichle backtest/research numbers in flat candles ke saath bane the.

**Demo mode:** demo candles synthetic hain (100 candle ki seedhi girawat + ek sweep + 3 candle), time bhi aage ka. Is par indicators "ajeeb" lagte hain – yeh asli bug nahi. Indicators sirf MT5 / live data par judge karein.

**Live MT5 par check karein:** PDH/PDL UTC din (00:00 UTC) par hain – MT5 ki D1 broker din (aksar 21/22:00 UTC) par; isliye MT5 ke D1 high/low se thora farq ho sakta hai. Agent ka OTE (sweep → MSS level) aur chart ka OTE (swing → impulse extreme) alag cheezen hain.

## v8.1 - Paper Web Feed imaandar + sahi, TradingView tab fix

**Masla:** Paper mode mein candles TradingView OANDA se alag, indicators scan ke baad badal jate, live candle sahi nahi, TradingView tab khali.

**Asal wajah (root causes):**
1. Label jhoota tha: "OANDA spot 100% exact" likha tha, lekin candles asal mein Yahoo **COMEX GC=F futures** ki hain (~10 min delayed). Spot sirf aakhri price ka quote hai.
2. Yahoo series ke aakhir mein ek be-waqt "live point" hota hai (jaise 15m mein 16:39). Sirf `[:-1]` drop hota tha, is liye abhi bann rahi candle "closed" maan li jati thi -> har scan par indicators repaint.
3. Basis (spot - futures) har call par naya: delayed futures vs abhi ka spot -> poori history har scan par upar neeche khisakti thi.
4. Volume na ho to fake 100 likha jata tha.
5. Live candle sirf polled ticks se banti thi (open = pehla poll) aur delayed closed candles ke baad gap.
6. get_tick hamesha age 0 batata tha, fallback par bhi.
7. TradingView: purana `tv.js` -> `s.tradingview.com/widgetembed` iframe 403 deta hai.

**Fix:**
- Imaandar naam/label + UI mein "PAPER FEED: candles COMEX GC=F ~N min delayed | basis | spot age".
- `closed_aligned()`: clock buckets par align, sirf woh candles jinka end <= Yahoo data clock.
- `basis()`: spot history ko SAME waqt ke Yahoo 1m close se match, median; 60s cache (approx ho to 10 min hold, label ke saath).
- Volume 0 (fake nahi). get_tick ki asli age.
- `LiveWebSource.get_forming_bar()`: aakhri closed candle ke baad ke saare buckets (Yahoo 1m + basis + spot ticks), gap-free; `/api/live_bar` ab `bars` + `feed` bhi deta hai.
- TradingView tab: naya official Advanced Chart embed (OANDA:XAUUSD). Load na ho to saaf message + "naye tab mein kholo" link.
- Strategy/trade rules mein koi tabdeeli NAHI. Tests: `test_v81_web_feed.py` (6 naye), kul 103 pass.

**Yaad rahe:** Paper candles TradingView OANDA ke saath kabhi 100% match nahi hongi, kyun ke feed alag hai (futures vs OANDA spot). Bilkul same candles sirf MT5 (apne broker) ya same OANDA feed se milengi.

## v8.2 - Data quality flags + gating, asli SPOT web feed (Dukascopy)

**Masla:** SMC markings (FVG, BOS/CHoCH, OB, liquidity) TradingView OANDA se alag. Wajah: web feed candles GC=F futures (~10 min delayed) thin.

**Fix:**
- Har source par `data_quality` / `is_delayed` / `is_proxy`:
  - MT5Source = `broker_live` (asli broker)
  - SpotWebSource = `spot_web` (Dukascopy spot, ~1 min)
  - LiveWebSource = `delayed_proxy` (GC=F futures ~10 min)
  - DemoSource = `synthetic`
- **Gating:** `delayed_proxy` par har trade plan BLOCKED/WAIT, waja: "Delayed futures feed (GC=F ~10m). Connect MT5 for live signals." Manual order aur Auto-Trader dono block. CLI scanner (gold_scanner.py) bhi yahi gate lagata hai. Paper source ka `execute_order` sirf paper book hai, MT5 mein kabhi nahi jata.
- **Banner:** dashboard banner + chart ke upar data quality banner (delayed/synthetic = laal, spot web = narangi, MT5 = chhupa). Plan card par "BLOCKED · DELAYED FEED".
- **Naya default web feed:** `SpotWebSource`, Dukascopy public chart feed (freeserv.dukascopy.com, XAU/USD BID). Closed candles asli SPOT, har TF Dukascopy ki apni (1MIN/5MIN/15MIN/1HOUR/4HOUR/1DAY), basis nahi. Forming candle = Dukascopy M1 + OANDA quote. Start par check hota hai; feed na chale to purana GC=F feed + BLOCKED plans.
- **MT5:** chart aur agents dono same `get_rates` (MT5 broker candles), forming candle MT5 `copy_rates_from_pos(0,1)` + tick se.

**Yaad rahe:**
- TradingView OANDA ke saath BILKUL same candles sirf OANDA ka apna feed de sakta hai.
- MT5 par chart aapke broker ki candles dikhata hai. Ye broker ke MT5 chart se match karega, OANDA se thora farq broker ka apna hai.
- Dukascopy spot OANDA ke qareeb hai (aam taur par ~$0.1-1), lekin exact nahi (alag liquidity provider, BID price).

Tests: `test_v82_data_quality.py` (7 naye), kul 110 pass.

## v8.3 - "Market giri lekin SELL signal kyun nahi?" deep audit (5 Nov 2026)

Replay: Dukascopy spot bars, 23:00 PKT (18:00 UTC) tak. Screenshot jaisi exact waja reproduce hui (range 40.1%, sweep nahi, major nahi).

**Timeline (PKT):**
- 16:15 candle ne 4134.11 high sweep kiya (extreme 4138.07) aur neeche close kiya (4133.54) = SELL sweep. ✔
- 17:30 candle ne 4122.05 ke neeche close kiya (4119.51) = CHoCH/MSS. ✔ Zone 70% premium. ✔
- SELL ruka: RVOL 0.98x < 1.0x (sirf 2% kam). Is ke ilawa D1 bias BULL ke khilaf 3 confluences chahiye (mile 2), aur 0.01 lot par risk $21.27 > allowed $7.50.
- 19:15 PKT tak MSS purana ho gaya (MSS_MAX_AGE_BARS=5) aur setup expire.
- Asal girawat 19:30 PKT candle (4121.5 -> 4096.5). Is ne 4138.07 high sweep NAHI kiya (high 4135.76), is liye naya SELL sweep nahi bana.
- Girawat ke baad price 1H range ke 27-41% (discount) mein. SELL sirf premium (>=50%) par = by design, chase nahi.

**Natija:** BUY/SELL logic mein ulta/asymmetric bug NAHI mila (mirror test se verify kiya). SELL rules ki wajah se ruka (by design).

**Asli bug mila (default OFF, approval chahiye):** "Major liquidity swept" check sirf `extreme >= level` dekhta tha. Price level se $100+ door ho to bhi 'swept' (e.g. Prior Asian High 4009 vs extreme 4138). `MAJOR_SWEEP_STRICT = True` sahi check karta hai (level cross + wapas andar close). Default False rakha kyun ke ye signals kam karega.

Tests: `test_v83_sell_symmetry.py` (3 naye), kul 113 pass.

## v8.4 - User ki manzoori se settings badli (5 Nov 2026) + RISK WARNING

**Kya badla (gold_config.py):**

| Setting | Pehle | Ab |
|---|---|---|
| RVOL_MIN | 1.0 | 0.95 |
| MSS_MAX_AGE_BARS | 5 | 8 |
| COUNTER_BIAS_MIN_CONFLUENCES | 3 | 2 |
| MAJOR_SWEEP_STRICT | False | True |
| MAX_RISK_USD | 10 | 25 |
| MAX_RISK_PCT_OF_BALANCE | 5% | 17% |

- Risk cap: $150 balance par $25 = ~16.7% risk per trade.
- Daily loss limit ($30) nahi badla. Is ka matlab: 1 bara SL ($21-25) ke baad us din aur trade mushkil.

**⚠️ RISK WARNING:** 16.7% risk per trade bohot zyada hai. 5-6 SL lagataar = account khatam. Sirf DEMO account par chalayein.

**Backtest** (Dukascopy M5 spot, 4 Apr 2025 - 4 Nov 2026, flat filler candles skip, balance $150, har 15 min scan):

| Profile | Trades | Win % | SL hits | Total R | PF | USD | Max DD |
|---|---|---|---|---|---|---|---|
| Purani settings (pre_v84) | 6 | 16.7% | 5 | -4.26R | 0.18 | -$29 | |
| **Nayi v8.4** | 72 | 25.0% | 42 | -7.94R | 0.82 | -$187 | 18.45R |
| v8.4 + loose major (test) | 141 | 22.7% | 79 | -16.56R | 0.80 | -$354 | |

- Nayi v8.4 mein BUY: 47 trades, PF 0.98. SELL: 25 trades, PF 0.51.
- Saaf baat: nayi settings se trades 12 guna zyada hain. Lekin natija abhi bhi MANFI hai, aur $ mein nuqsan ZYADA hai (bara risk). Backtest mein $150 account khatam ho jata.

**5 Nov 17:30 PKT SELL:** nayi settings ke saath bhi TRIGGER NAHI hota. Waja: MAJOR_SWEEP_STRICT=True. Us din ka "major" tag nakli tha (Prior Asian High 4009 vs wick 4138). Asli sweep sirf 4134 local high ka tha. Strict OFF ho to 17:30 PKT par GRADE A SELL approve hota (entry 4119.36, SL 4140.69, TP1 4084.37, lot 0.01, risk $21.33). Price ka high 4135.76 raha (SL hit nahi), aur 20:45 PKT par TP1 hit = jeet.

Tests: purane demo-pipeline tests conftest mein loose major ke saath (synthetic sweep asli cross nahi karta). Small-account test $20 par. Kul 114 pass.

## v8.5 - Signal research (poori detail: SIGNAL_RESEARCH_URDU.md)

**Asal masla:** $150 account par risk cap sirf tight-SL trades guzarne deta tha. Yehi trades harte hain (PF 0.2-0.96). Normal 1.5-2.5 ATR SL wale trades jeette hain (PF 1.86), lekin chhote account par block ho jate the.

**Config badla** (research variant (c); dono halves mein v8.4 se behtar):

| Setting | Pehle | Ab |
|---|---|---|
| RVOL_MIN | 0.95 | 1.2 |
| ALLOWED_SESSIONS (naya knob) | - | NEW YORK + ASIAN |
| DISCOUNT_MAX_PCT / PREMIUM_MIN_PCT | 50 / 50 | 100 / 0 (gate off) |
| REQUIRE_MAJOR_LIQUIDITY | True | False |
| COUNTER_BIAS_MIN_CONFLUENCES | 2 | 0 |

**Natija** ($150, $25 cap, 4 Apr 2025 - 4 Nov 2026):

| Version | Trades | PF | Total R | USD |
|---|---|---|---|---|
| v8.4 | 72 | 0.82 | -7.94R | -$187 |
| v8.5 | 144 | 1.27 | +20.9R | +$428 |

- Halves PF: v8.5 = 1.30 / 1.25. v8.4 = 1.41 / 0.27.

⚠️ Max DD 17R (~$350). $150 account replay mein ek dafa $0 se neeche gaya. Edge kamzor aur poore period se chuna gaya (pure OOS nahi). **Sirf DEMO.** Asli hal: cent/micro account.

Tests: `test_v85_research.py` (ALLOWED_SESSIONS gate). Kul 116 pass.
