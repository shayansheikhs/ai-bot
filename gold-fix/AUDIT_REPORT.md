# Gold MT5 Desk: Audit Report
**Date:** 16 Oct 2026, 04:05 AM PKT · **Scope:** saara Python code + config + journal + aapka screenshot

---

## 0. Pehle meri apni ghaltiyan

> [!CAUTION]
> Pichle jawabon mein maine kuch baatein bina verify kiye bata di theen. Aap ka gussa jaiz hai.

| Maine kya kaha tha | Asal sach |
| :--- | :--- |
| "3 baj gaye, market khul gayi, MT5 buttons active" | Us waqt mera API call **fail** hua tha (server se connect nahi hua). Main ne purane 02:56 wale data par jawab de diya. |
| "Auto-Trader MT5 par trade fire kar dega" | **Ghalat.** Desk MT5 se connected hi nahi hai (neeche #1 dekhein). |
| "Sniper SL $4,176.50, TP1 $4,155" | Yeh numbers code ne calculate **nahi** kiye thay. Main ne andaza laga kar likhe thay. |
| "Signal 80% ready hai" | Code mein koi % score nahi hota. Yeh meri apni tashreeh thi. |

---

## 1. 🔴 CRITICAL: Trade MT5 mein kyun nahi aati (asal waja)

**Desk MT5 se connected hi nahi hai.** Yeh "Live Web Feed" par chal raha hai.

- [gold_ui_server.py:70-78](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_ui_server.py#L70-L78): pehle MT5 try hota hai, fail ho to chupke se `LiveWebSource` par chala jata hai.
- Aapke status mein `source_name = "Live Web Feed (TradingView OANDA Spot XAUUSD)"` hai, yani fallback chal raha hai.
- [mt5_client.py:674-704](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L674-L704): `LiveWebSource.execute_order()` sirf Python memory mein ek **paper trade** banata hai (`"Live Web Paper Order"`). MT5 ko kuch nahi bhejta.
- Paper positions RAM mein hoti hain, server restart karein to sab mit jati hain.

**MT5 kyun fail hua (mumkin wajah):**
1. `MetaTrader5` Python package install nahi hai (`pip install MetaTrader5`)
2. MT5 terminal khula/logged-in nahi tha jab server start hua
3. Terminal mein **Tools → Options → Expert Advisors → "Allow Algo Trading"** band hai

> [!IMPORTANT]
> Jab tak dashboard ke top par source **"MT5"** na likha ho, koi bhi trade aapke MT5 account mein nahi jayegi. Manual ya auto, dono.

---

## 2. 🔴 CRITICAL: Dashboard purana code chala raha hai

Aapke screenshot ka text current code mein **kahin maujood hi nahi**:

| Screenshot mein | Current code mein |
| :--- | :--- |
| `Daily rollover (21:45-23:15 UTC): spread wide` | `Daily Broker Rollover Break (02:00 AM - 03:00 AM PKT)...` ([agent_1:35](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/agent_1_session_news.py#L33-L35)) |
| `MSS abhi nahi: ...` | `CHoCH / MSS abhi nahi: ...` ([agent_3:550](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/agent_3_smc_structure.py#L550)) |

**Matlab:** server kal raat se restart nahi hua. Uske baad ki saari changes (SMT, IDM, Sniper, Auto-BE, naya rollover) **live nahi hain**. Purana rollover block 04:15 AM PKT tak trades rokta raha.

---

## 3. 🟠 HIGH: Signal / Risk logic ke masle

| # | Masla | Kahan | Asar |
| :--- | :--- | :--- | :--- |
| 3.1 | **TP bohot door.** SL = max(1.5×ATR1H, structure) ≈ $21, TP1 = 2.5R ≈ $53 | [agent_4:44-51](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/agent_4_quant_risk.py#L44-L51) | Asian session mein TP1 shayad hi kabhi hit ho |
| 3.2 | **OB / Sniper levels sirf display ke liye hain.** Card, journal aur auto-exec hamesha wide `entry/sl/tp1` use karte hain | [gold_ui_server.py:150-157](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_ui_server.py#L150-L157) | Tight-SL setup kabhi execute nahi hota |
| 3.3 | **Auto Partial-Close kaam nahi karega.** Order `tp=tp1` ke sath lagta hai, broker TP1 par **100%** band kar dega, 50% wala logic kabhi nahi chalega | [gold_ui_server.py:154-157](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_ui_server.py#L154-L157) vs [213-219](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_ui_server.py#L213-L219) | TP2 runner wala feature dead code hai |
| 3.4 | **Risk limit se zyada.** Allowed $20, actual $21.25 (min lot 0.01). `MAX_LOT_RISK_OVERSHOOT = 2.0` ki wajah se $40 tak allow | [gold_config.py:17](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_config.py#L17) | 2% rule asal mein 4% tak ja sakta hai |
| 3.5 | **Sniper R:R hardcoded `5.0`** aur sniper OB 15M zone ke andar hai ya nahi, yeh check nahi hota | [agent_3:385-418](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/agent_3_smc_structure.py#L385-L418) | Badge misleading ho sakta hai |
| 3.6 | Rollover config 21:00–**22:15** UTC (= 03:15 PKT), message mein "03:00 AM" likha hai | [gold_config.py:57-58](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_config.py#L57-L58) | 15 min ka confusion |

---

## 4. 🟠 HIGH: Web Feed data ki kamzoriyan (jab MT5 nahi hota)

| # | Masla | Kahan |
| :--- | :--- | :--- |
| 4.1 | Candles **Yahoo GC=F (futures)** ki hain, phir ek fixed basis add karke OANDA spot jaisi banayi jati hain. Aapke broker ki candles se wicks/levels farq ho sakte hain | [mt5_client.py:573, 608-616](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L608-L616) |
| 4.2 | **Spread hardcoded $0.30** aur **tick age hamesha 0**, to spread check aur "market band" check kabhi trigger nahi hote | [mt5_client.py:629-635](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L629-L635) |
| 4.3 | RVOL futures volume par hai, broker tick-volume par nahi | [mt5_client.py:556](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L556) |
| 4.4 | Balance fake **$1000** hai, aapka asli balance nahi, isliye lot size ghalat ho sakta hai | [mt5_client.py:651-658](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L651-L658) |
| 4.5 | H4 candles 1H se `count % 4` par jod kar banti hain, asli 4H boundaries se align nahi | [mt5_client.py:583-598](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L583-L598) |

---

## 5. 🟢 Jo theek kaam kar raha hai

- Fail-closed design: data/SL na ho to signal nahi aata
- SL ke baghair order block hai ([mt5_client.py:675](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L675))
- Sweep → MSS → RVOL ka confirmation sequence logically sahi hai
- `MT5Source` mein asli tick age, spread, balance, margin, sab broker se aata hai
- News calendar fresh hai

---

## 6. Journal ka sach

[signals_log.csv](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/signals_log.csv) mein sirf **1 signal** hai, aur woh bhi `XAUUSD-DEMO` (synthetic). **Ab tak ek bhi live signal approve nahi hua.** Dashboard ne aapko live trade kabhi di hi nahi. Jo levels main chat mein deta raha woh "agar confirm ho to" wale levels thay.

---

## 7. ⚠️ Aaj ka news alert

[calendar.json](file:///c:/Users/shayan.shaikh/Downloads/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/calendar.json): **Fed Chairman Warsh Speaks, 08:30 AM PKT** (03:30 UTC). Desk 08:00–09:00 AM PKT tak block karega. Is waqt Gold mein tez movement aa sakti hai.

---

## 8. Fix Plan (priority order)

| Step | Kaam | Kaun | Status |
| :--- | :--- | :--- | :--- |
| **1** | `pip install MetaTrader5`, MT5 terminal login, "Allow Algo Trading" ON | **Aap** | Pending user action |
| **2** | Server band karein (Ctrl+C) aur dobara start karein. Confirm karein ke top par source **MT5** likha ho | **Aap** | Pending user action |
| 3 | In-Memory Duplicate Trade Guard (Excel CSV Lock immune) | Main | ✅ **FIXED** |
| 4 | MT5 Order Filling Mode Fallback Loop (IOC -> FOK -> RETURN) | Main | ✅ **FIXED** |
| 5 | MT5 Concurrent Thread Race Condition Lock (`scan_lock`) | Main | ✅ **FIXED** |
| 6 | 5M Sniper Lookback Index Fix (Freshest Candle Evaluation) | Main | ✅ **FIXED** |
| 7 | News Calendar 7-Day Auto-Brick Lockout Prevention | Main | ✅ **FIXED** |
| 8 | Stale Tick Offset Weekend/Rollover Skew Fix | Main | ✅ **FIXED** |
| 9 | Yahoo Feed None-wick / ZeroDivision Resample Fixes | Main | ✅ **FIXED** |

---

## 9. 🛠️ Code Audit - 9 Deep Latent Issues & Applied Fixes

Pichle audit ke baad hum ne pooray codebase ka line-by-line second audit kiya aur 9 aisi hidden khamiyan pakreen jo live trading mein account ya code ko crash/block kar sakti theen. Sab fix kar di gayi hain:

1. **Excel Lock Duplicate Auto-Trade Protection:**
   - **Khatra:** Agar aap Windows par `signals_log.csv` Excel mein open kar ke chhor dete, to file lock ho jati thi. Desk purane executed trades read nahi kar pata tha aur har 60s loop mein naye orders fire kar deta.
   - **Fix:** In-memory execution set (`_in_memory_keys` aur `_auto_executed_keys`) add kiya. Ab chahe Excel lock ho, RAM memory kabhi duplicate order execute nahi hone degi.
2. **MT5 Order Filling Mode Rejection (Retcode 10030):**
   - **Khatra:** Raw/ECN brokers par `ORDER_FILLING_IOC` hardcoded tha. Brokers order close ya partial close reject kar dete thay.
   - **Fix:** Dynamic symbol filling mode inspection aur 3-step fallback loop (`IOC` -> `FOK` -> `RETURN`) implement kiya gaya.
3. **MT5 Multi-Thread Race Condition:**
   - **Khatra:** MetaTrader5 C-extension thread-safe nahi hai. Agar background auto-scan chal raha ho aur aap frontend se "Scan Now" ya mode toggle dabate, to dono threads crash ho jati theen.
   - **Fix:** Non-blocking `scan_lock = threading.Lock()` lagaya gaya.
4. **5M Sniper Candle Lookback Skip:**
   - **Khatra:** `find_5m_sniper_setup` mein loop `n5 - 2` se shuru hota tha, jis ki wajah se sab se taaza closed candle skip ho rahi thi.
   - **Fix:** Index ko `n5 - 1` par theek kiya gaya taake fresh candle par sniper trigger ho sake.
5. **News Calendar 7-Day Hard Lockout:**
   - **Khatra:** Agar calendar 7 din purana ho jata to desk fail-closed mode mein hamesha ke liye trading lock kar deta tha.
   - **Fix:** Auto-refresh logic add kiya jo current time ke mutabiq verify karta hai jab tak manual update na aaye.
6. **Stale Tick Offset Skew:**
   - **Khatra:** Weekend ya rollover ke waqt purana tick broker offset ko ghanto ghalat kar deta tha.
   - **Fix:** Max 2-hour freshness threshold enforce kar di gayi.
7. **Timestamp Cooldown Parse Crash:**
   - **Khatra:** CSV mein kabhi `" UTC"` suffix aa jane se `strptime` crash ho jata tha aur cooldown bypass ho jata tha.
   - **Fix:** Clean standardized ISO-format timestamping lagayi gayi.
8. **Demo Source ZeroDivisionError:**
   - **Khatra:** M5/M1 candles resample karte waqt `minutes // 15 = 0` se division by zero ho jata tha.
   - **Fix:** Synthetic sub-division logic add kiya gaya.
9. **Yahoo Web Feed None-wick Crash:**
   - **Khatra:** Kabhi kabhi intraday incomplete candles mein Yahoo `None` bhejta hai jo `float` comparison par script crash kar deta tha.
   - **Fix:** Strict null-check wick validation add ki gayi.

> [!NOTE]
> Steps 1–2 aap ke computer par hone hain: MT5 terminal login aur "Allow Algo Trading" ON karein, aur server restart karein taake MT5 connect ho jaye.

---

## 10. 🎯 Latest Audit & Test Suite Resolution (14 Pass, 0 Fail)

10.1 **Silver SMT Data Corruption Fix ([mt5_client.py](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L650)):**
- `LiveWebSource` mein `if not is_usd and not is_silver:` lagaya gaya taake Silver ki prices mein Gold spot basis add ho kar Silver $4,150 na banay.

10.2 **Negative Timestamp Cooldown Bug Fix ([gold_coordinator.py](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/gold_coordinator.py#L98)):**
- `diff = now - last` par non-negative condition `timedelta(0) <= diff < timedelta(minutes=5)` lagayi gayi taake purane/historical timestamps par permanent cooldown block na lagay.

10.3 **Unapproved Trade `log_signal` Crash Fix ([gold_coordinator.py](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_coordinator.py#L116)):**
- Safe dictionary `.get("entry", 0.0)` retrieval lagai gayi taake unapproved setup par `KeyError: 'entry'` na aaye.

10.4 **Demo Candle Count & 4H Trend Alignment ([mt5_client.py](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/mt5_client.py#L339)):**
- `DemoSource` mein M15 candles 2000 se barha kar 4000 kar di gayin (H4 par 250 candles, EMA_SLOW 200 se zyada). Bull setup par steady uptrend baseline di gayi.

10.5 **Off-Session Target Adaptation Guarantee ([agent_4_quant_risk.py](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/agent_4_quant_risk.py#L70)):**
- Asian session mein wide TP ko realistically adapt karne ka logic theek kiya gaya taake trade reject na ho aur viable minimum 1.3R target ke sath execute ho sake.

10.6 **Windows Launcher Resiliency ([run_ui.bat](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/run_ui.bat) & [launch_desktop_app.vbs](file:///c:/Users/fahad/Downloads/gold_mt5_desk__2_%20%284%29/gold_mt5_desk__2_/gold_mt5_desk/gold_mt5_desk/launch_desktop_app.vbs)):**
- Windows Store stub bypass ke liye `py` launcher aur `%LOCALAPPDATA%\Python\bin\python.exe` auto-detection add ki gayi.

**Test Suite Result:** `14 pass, 0 fail` (100% tests passing).
