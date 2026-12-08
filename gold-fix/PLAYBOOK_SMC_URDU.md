# 🏛️ ANTIGRAVITY XAUUSD TRADING DESK — CORE PLAYBOOK & DECISION ENGINE SPEC

> **Purpose for Future Agents & Developers**:  
> Yeh file Antigravity Trading Desk ka dimagh (Brain & Rulebook) hai. Agar koi bhi doosra coding agent ya doosra Antigravity account is codebase ko scan kare, to usko exactly pata hona chahiye ke **market jab aisi chale to trade deni hai, aur jab aisi chale to trade BLOCK karni hai.**

---

## 🧭 SECTION 1: 4H & 1H Trend Bias Rules (HTF Trend Alignment)

### Rule 1.1: Trend Ke Khilaf Blind Trade LENA MANA HAI (75%+ Failure Rate)
- **Market State**: Agar 4H Trend `BEAR` hai (EMA50 < EMA200 aur 1H ADX > 25):
  - **Sakt Hidayat**: Counter-trend BUY signal dena **strictly blocked** hai!
  - **Saboot (Historical Proof)**: Dukascopy ke 1256 trades ke data me counter-trend reversal buys ka win-rate sirf 25%-30% tha aur PF 0.73 tha.
  - **Exception**: BUY sirf aur sirf tab allow hogi jab 15M timeframe par ek confirmed **MSS (Market Structure Shift)** candle ban jaye jo prior swing high ke upar RVOL > 1.2x ke sath body close kare.

---

## 🎯 SECTION 2: Kab SELL Trade Leni Hai? (Why & When We Enter Short)

Hamara desk SELL trade sirf tab deta hai jab **5 Confluences** match hon:

```
[4H BEAR Trend] + [Liquidity Sweep of High] + [Pullback into FVG / Orderblock] + [Institutional CVD Falling] = HIGH PROBABILITY SELL
```

### Scenario A: High-RR Pullback Retest SELL (⭐⭐⭐⭐⭐ BEST SETUP)
1. **Kyun lete hain?**
   - Jab Gold waterfall crash karta hai, to retail traders girte hue market ke peeche bhagte hain. Lekin smart money wahan exit karti hai aur price ko wapis upar **liquidity lene (saans lene)** ke liye pullback karwati hai.
   - Jo level pehle strong Support tha (e.g. `$3628` ya `$3665`), break hone ke baad wo **Strong Resistance (Breaker Block)** ban jata hai.
2. **Execution Rule**:
   - Market par late enter nahi hona.
   - **Sell Limit** order lagana hai: M15 FVG ya Bearish Order Block ke Mean Threshold (50% midpoint) par.
   - **Stop Loss**: M15 Rejection Wick ke $1.50 upar (sirf $6 se $9 ka risk).
   - **Target**: Recent Swing Low (TP1) aur agla HTF Liquidity Pool (TP2).
   - **Risk-to-Reward**: Minimum 1:3 se 1:6.

### Scenario B: Momentum Breakdown SELL (⭐⭐⭐⭐)
1. **Kyun lete hain?**
   - Jab market ek consolidation base (e.g. multi-hour low) banaye aur price us low ko high volume ke sath tod kar niche close kare.
2. **Execution Rule**:
   - **Sell Stop** order lagana hai: Low tootne se 50 cents neeche (e.g. Low `$3550` ho to Sell Stop `$3549.50`).
   - Jaise hi price break kare, broker foran enter karwa deta hai.
   - **Target**: Agla Round Century Level (e.g. $3550 se $3525, $3525 se $3500).

---

## 🚫 SECTION 3: Kab Trade NAHI Leni? (Why Trades Are Blocked / Wait Decision)

Antigravity agent ko in 3 halaat me **strictly WAIT / BLOCK** karna hai:

### 1. Daily Broker Rollover Window (03:00 AM – 04:15 AM PKT / 17:00 – 18:15 NY)
- **Wajah**: New York day close ke baad banks apni daily swap aur interest accounts settle karte hain. Spreads $0.30 se barh kar $2.50 tak chale jate hain.
- **Rule**: Is 1 ghante 15 minute me desk **trading completely freeze** rakhta hai taake spread se loss na ho.

### 2. Chasing The Bottom / Late Execution
- **Wajah**: Jab Gold already $50-$80 ek hi wave me gir chuka ho (e.g. $3689 se $3630), to bottom par ja kar sell dabana suicidal hota hai. Wahan aksar market short-squeeze bounce karti hai.
- **Rule**: Agar price move ke 80% raste par pohnch chuki hai to desk "LATE FILL / EXTENDED" block lagata hai aur agle pullback ka intezar karta hai.

### 3. Asian Open Judas Swing Window (05:00 AM – 05:15 AM PKT / 00:00 – 00:15 UTC)
- **Wajah**: Tokyo/Sydney open ke pehle 15 minute me market fakeout liquidity sweep maarti hai.
- **Rule**: Stop Loss ko kabhi bohot tight round number par na rakhein. SL ko hamesha institutional rejection high ke $2 upar rakhein taake fakeout wick SL ko na chuye.

### 4. Parabolic Short Squeeze & Circuit Breaker (Max 2 Losses per Session)
- **Wajah**: Jab Gold single day me $140 crash ho jaye aur bottom ($3426) par aggressive delta absorption shuru ho, to London Close / NY afternoon me retail shorts ko liquidate karne ke liye vertical $90+ rally aati hai. Aise waqt bar bar sell dabana continuous stop out karwata hai (revenge trading trap).
- **Rule**: Agar kisi session me 2 consecutive SL hit ho jayein to desk foran **Circuit Breaker** trigger karta hai aur trading FREEZE kar deta hai. Desk revenge trade nahi karta taake accumulated profits (e.g. +$68.95 / +689 Pips) mehfooz rahein. Agli fresh entries sirf Daily Candle Close (03:00 AM PKT) aur Asian Session (05:00 AM PKT) ke baad structure reset par allow hoti hain.

---

## 🛡️ SECTION 4: Stop Loss & Risk Management Formula (Zero Fear Trading)

Har Antigravity bot aur trader ko yeh formula zehan-nasheen rakhna hai:

$$\text{Risk per Trade} = \text{Lot Size} \times \text{Stop Loss Distance} \le 2\% \text{ of Balance}$$

1. **Lot Size Rule**:
   - Small Account ($150 - $500) par **sirf aur sirf 0.01 lot** allow hai.
   - 0.01 lot par agar $8 ka SL hit ho to total loss sirf **$8 (Aath Dollar)** hota hai.
   - Is se trader ka zehni darr khatam ho jata hai.
2. **Break-Even Rule**:
   - Jaise hi trade +1.0R ya +1.5R profit me jaye (e.g. entry se +$10-$15 move kare):
   - **Stop Loss ko foran Entry Price par shift karna lazmi hai.**
3. **Partial Profit Taking**:
   - TP1 par 50% lot close karni hai aur profit book karna hai.
   - Baqi 50% ko trailing stop ke sath agle macro targets tak ride karna hai.

---

## 🤖 SECTION 5: Future Agent Integration (Machine-Readable Verification)

Jab bhi koi naya Antigravity script ya agent run ho:
1. `src.get_rates("H4", 100)` se 4H trend check kare: `EMA50 < EMA200 -> ONLY SELL`.
2. `src.get_rates("M15", 50)` se recent Order Blocks aur FVGs identify kare.
3. `agent_1_session_news.py` se verify kare ke rollover ya major red-folder news nahi hai.
4. Confluence Score calculate kare: Agar `Score >= 70` aur `Risk-to-Reward >= 1:2.5` ho, to **Instantly Alert Emit Kare**!
5. Nateeja `signals_log.csv` me reason ke sath append kare.

---

## 🧠 SECTION 6: KABHI DOBARA YEH GHALTI NAHI KARNI (3 Fatal Mistakes Post-Mortem & Iron Rules)

> **Antigravity Brain Memory Directive**:  
> Trade #7 aur Trade #8 ke stop loss lagne ke baad yeh 3 ghaltiyan identify hui hain. Kisi bhi halat me koi future agent ya trader yeh repeat NAHI karega:

### ❌ Fatal Mistake #1: Level / Orderblock Ko Touch Hote Hi Andha Enter Hona
* **Kiya Ghalti Hui?**  
  Humne dekha ke price `$3458` (M15 OB) aur `$3501` (Century $3500) par aayi, aur humne foran Sell bol diya. Yeh "Level Blindness" hai.
* **Smart Money Haqeeqat:**  
  Level ya Order Block sirf **Wait & Watch Zone (POI)** hota hai. Jab tak price us zone me ja kar M5 timeframe par neeche ka swing low na tode (**M5 MSS / CHoCH with displacement**), tab tak SELL NAHI LE SAKTE!
* **Naya Iron Rule (Hard Constraint):**  
  Agar price vertical green candles ke sath parabolic speed se level ki taraf aa rahi hai, to samne hath nahi rakhna. Pehle price ko reject hone do, M5 par pehli bearish candle aur internal structure breakdown hone do, phir enter karo!

### ❌ Fatal Mistake #2: $140 Crash Ke Baad Bottom Par "Absorption" Ko Ignore Karna
* **Kiya Ghalti Hui?**  
  Gold subah se `$3565` se `$3426` tak $140 gir chuka tha. `$3426` par CVD Orderflow ne warning di: `Warning: Delta Divergence (Price down, CVD up - Absorption Detected)`. Iska matlab tha ke smart institutions retail sellers ka maal absorb karke short squeeze ki tayari kar rahe hain. Humne 4H trend indicator (lagging) ko dekh kar sell dhoondhi.
* **Naya Iron Rule (Hard Constraint):**  
  Agar single-day drop **> $80 / oz** ho chuka ho aur CVD Orderflow **Absorption / Delta Divergence** detect kare, to new sell entries **STRICTLY FREEZE** rahengi jab tak ke market ka naya consolidation base na ban jaye!

### ❌ Fatal Mistake #3: London Close Profit Taking Window (20:30 – 22:30 PKT)
* **Kiya Ghalti Hui?**  
  London close ke waqt European banks apne din bhar ke short profits book karte hain. Short close karne ka matlab hota hai market me trillions ke **BUY MARKET ORDERS** aana. Is time short rally vertical hoti hai.
* **Naya Iron Rule (Hard Constraint):**  
  London Close window me chalte hue rally ke raste me pending sell limit lagana ban hai. Trading sirf NY Session Open ya Asian Open par fresh structural boundary se hogi.

---

## 🔒 SECTION 7: Quantitative Summary & Iron Discipline
1. **0.01 Lot Saved The Desk**: Agar lot size 0.01 na hoti to $95 ki is vertical rally me account blast ho chuka hota. 0.01 ki wajah se 3 losses milakar sirf $42 gaye aur pichle 4 wins ka **+$68+ net green profit** 100% mehfooz raha.
2. **Circuit Breaker Active**: Ek session me 2 SL ke baad trading stop. Revenge trading = Account suicide. Agli trading sirf fresh session open par hogi.

---

## 🚀 SECTION 8: V3.0 BACKTEST-PROVEN UPGRADES (18-Month Dukascopy Research Proof)

> **Quantitative Research (`research/LIVE_SCANNER_BACKTEST_REPORT.md`):**  
> 109,656 M5 candles (May 2025 – Nov 2026) par audit aur walk-forward testing ke baad **v3.0 rules** prove hue:
> - **Baseline (`v2.1`):** Win `36.2%`, PF `1.07`, `+49.31R` across 1,444 trades, Max DD `31.02R`
> - **v3.0 Winner (`E5`):** Win **`47.6%`**, PF **`1.37`**, **`+70.71R`** across 376 trades (`H1 PF 1.41`, `H2 OOS PF 1.36`, ALL 4 Quarters Positive, Max DD halved to `16.13R`)

### Proven Rules (Ab Scanner Code Me Hardcoded):
1. **Sirf Proven Triggers Allow:** `M5_FAST_DISPLACEMENT` (Sym), `DYNAMIC_BREAK` (Sym), `M15_DISP` (Sym), aur `STAIR_STEP_SELL`.
   - *Permanently Disabled Bleeders:* Blind `CLIMACTIC_V_BUY` (`PF 0.79`, `-7.74R`), random `M5_SWEEP` wicks (`PF 1.00`, `-0.57R`), aur `STAIR_STEP_BUY` (`PF 0.84`, `-6.27R`).
2. **Volume Filter (`RVOL M15 >= 1.2x`) + `4H Trend` Strict Alignment:** Dead chop ko block karta hai (`H2 PF` ko `1.15` se `1.40` tak push kiya).
3. **40% Pullback Retrace Entry + Live-Tick Drift Guard:** Chalti candle ke close par chase nahi karna (web feed ~4 min lag karta hai). `40%` pullback limit zone par entry + agar price already SL ki taraf bounce kar chuki ho to signal auto-reject!
4. **True 6-Bar M5 Swing SL (`0.75x – 1.65x ATR`):** Kabhi SL ko swing high ke andar chota nahi karna. Agar swing door ho to setup reject!
5. **No Premature Break-Even (`+1.0R` BE Choked Winners):** `60%` lot TP1 (`+1.5R`) par close karein aur SL ko Entry par shift karein; baqi `40%` runner TP2 (`+2.5R`) tak ride karein.
