# Gold Desk Signal Research (v8.5) - masla kya hai aur kya kaam karta hai

**Data:** Dukascopy XAUUSD M5 spot, 4 Apr 2025 - 4 Nov 2026 (flat filler candles skip).
- Spread $0.30 shamil hai. Har 15 min scan, BUY + SELL dono.
- "R" = SL ke barabar risk ki ikai. +1R = jitna risk utna profit.

## 1. Sab se bara masla: $150 account strategy ka SL afford nahi kar sakta

Strategy ka natural SL gold par aam taur par **$30-40** hai. Ye 1H ATR ka 1.5-2.5x banta hai.
- 0.01 lot (sab se chhota) par is ka matlab $30-40 risk.
- $150 balance par risk cap (pehle $7.50, v8.4 mein $25) sirf **tight SL wale** trades ko guzarne deta hai.
- Wohi trades sab se kharab hain.

| Same gates (v8.4) | Trades | Median SL | PF | Total R |
|---|---|---|---|---|
| $150 account (risk cap laga) | 72 | $20 | 0.82 | -7.94R |
| Risk cap ke baghair (R-mode) | 78 | $35 | **1.31** | **+10.55R** |

SL / ATR bucket (risk cap ke baghair):

| SL / ATR | Trades | PF |
|---|---|---|
| 1.0-1.5 | 6 | 0.20 |
| **1.5-2.5** | 49 | **1.86** |
| >2.5 | 23 | 0.84 |

**Natija:** account size ki wajah se system apne hi achhe trades (normal SL) chhor deta hai aur bure (tight SL) leta hai. Ye flag ka nahi, **account/lot size ka structural masla** hai.

- $5 risk ($150 ka 3.3%) par 0.01 lot ke saath **ek bhi trade possible nahi** tha. Backtest (b): 0 trades.
- Iske liye **cent/micro account** chahiye (0.001 lot), ya bara balance ($600+ for 5% risk).

## 2. Feature study (233 candidate setups, gates khol kar, har setup ka asli outcome)

Sab ka total: 233 trades, win 35.6%, PF 1.30, +31.25R. Lekin pehla aadha (Apr 2025 - Jan 2026) **manfi** (-4.74R, PF 0.88) aur doosra aadha +35.98R (PF 1.56). Yaani edge regime par depend karta hai.

| Gate / feature | Bucket | Trades | Win % | Avg R | PF |
|---|---|---|---|---|---|
| RVOL | <0.95 | 16 | 31% | -0.11 | 0.80 |
| RVOL | 0.95-1.2 | 28 | 29% | -0.15 | 0.74 |
| RVOL | **>=1.2** | 189 | 37% | +0.20 | **1.48** |
| Session | ASIAN | 75 | 37% | +0.18 | 1.45 |
| Session | **NEW YORK** | 82 | 40% | +0.30 | **1.72** |
| Session | LONDON | 26 | 35% | -0.01 | 0.97 |
| Session | OFF-SESSION | 50 | 26% | -0.14 | 0.74 |
| 4H trend | saath (with) | 104 | 38% | +0.17 | 1.39 |
| 4H trend | neutral | 109 | 35% | +0.14 | 1.32 |
| 4H trend | khilaf (counter) | 20 | 30% | -0.09 | 0.83 |
| D1 bias | saath | 138 | 36% | +0.13 | 1.28 |
| D1 bias | khilaf | 95 | 36% | +0.14 | 1.34 |
| Premium/Discount | "sahi" zone | 60 | 30% | +0.07 | 1.16 |
| Premium/Discount | "ghalat" zone (momentum) | 173 | 38% | +0.16 | 1.35 |
| Major level sweep (strict) | haan | 80 | 35% | +0.11 | 1.24 |
| Major level sweep (strict) | nahi | 153 | 36% | +0.15 | 1.33 |
| BOS confirm | haan | 31 | 36% | +0.35 | 1.85 |
| Day | Fri | 44 | 39% | +0.37 | 1.85 |
| Day | Mon | 46 | 37% | -0.07 | 0.86 |

**Kya kaam nahi karta (data ke mutabiq):**
- Premium/Discount gate ulta asar karta hai.
- Major-liquidity requirement ka koi edge nahi.
- D1 bias confluence ka koi farq nahi.
- London aur Off-session manfi.
- RVOL < 1.2 manfi.

**Exit rules** (wahi 233 setups):

| Exit | Win % | Total R | PF |
|---|---|---|---|
| Abhi (BE 1R + trail) | 35.6% | +31.25 | 1.30 |
| BE off | 42.9% | +28.71 | 1.25 |
| BE 1.5R | 41.6% | +29.10 | 1.26 |
| TP1 par 50% partial | 39.5% | +25.01 | 1.24 |
| Sirf TP1, koi BE nahi | 44.6% | +17.15 | 1.15 |
| Fixed 2R | 42.9% | +12.53 | 1.11 |
| Fixed 1R | 49.4% | +0.73 | 1.01 |
| 4 ghante time-stop | 45.9% | -14.17 | 0.76 |

Exit rule mein koi wazeh behtari nahi. Time-stop nuqsan deh. Edge runner (TP2/trail) se aata hai.

## 3. Full replay variants (R-mode = risk cap ke baghair; USD = R x $5)

| Variant | Trades | Win % | PF | Total R | Max DD (R) | USD @ $5 | H1 PF | H2 PF |
|---|---|---|---|---|---|---|---|---|
| (a) v8.4 abhi (R-mode) | 78 | 37.2 | 1.31 | +10.55 | 9.49 | +$53 | 1.30 | 1.31 |
| (a) v8.4 asli $150 ($25 cap) | 72 | 25.0 | 0.82 | -7.94 | 18.45 | -$40 (asli -$187) | 1.41 | **0.27** |
| (b) RVOL 1.0 + HTF + killzone (R-mode) | 38 | 42.1 | 1.27 | +4.73 | 4.31 | +$24 | 1.20 | 1.31 |
| (b) $5 risk asli $150 | **0** | - | - | - | - | - | - | - |
| **(c) best: RVOL 1.2 + sirf NY/Asian + no counter-4H + zone/major/bias gates off** | 149 | 41.6 | **1.86** | **+49.65** | 6.79 | +$248 | 1.38 | 2.06 |
| (d) sirf trend continuation | 18 | 44.4 | 1.92 | +5.78 | 3.04 | +$29 | **0.70** | 3.22 |
| (e) best + BE off | 146 | 52.1 | 1.79 | +51.01 | 8.58 | +$255 | 1.72 | 1.82 |
| (c) best, asli $150 ($25 cap) | 144 | 29.9 | 1.27 | +20.91 | 17.25 | asli +$428 | 1.30 | 1.25 |
| (e) best + BE off, asli $150 | 139 | 38.1 | 1.33 | +28.38 | 16.25 | asli +$578 | 1.53 | 1.17 |

H1 = 4 Apr 2025 - 19 Jan 2026, H2 = 20 Jan - 4 Nov 2026.

## 4. Imaandari se

- **(c) dono halves mein current se behtar hai:** asli $150 par PF 1.30 / 1.25, jabke current ka 1.41 / 0.27.
- **Lekin ye pure out-of-sample nahi.** Filters poore period ke study se chune gaye. Sirf pehle aadhe ke study par koi bhi filter combo musbat nahi tha (best ≈ -0.8R). Matlab edge kamzor hai aur 2026 ke trending market par zyada tika hai.
- **Asli $150 ($25 risk) par drawdown $340-430 tak.** Replay mein (c) ka equity 9 Jul 2025 ko $0 se neeche gaya; (e) $18 tak gira. Yaani asli account khatam ho jata.
- **(d) trend-only:** sirf 18 trades, H1 manfi. Robust nahi.

## 5. Kya badla (config) aur structural mashwara

**v8.5 config mein (c) lagaya gaya:**
- `RVOL_MIN` = 1.2
- `ALLOWED_SESSIONS` = (NEW YORK, ASIAN)
- `DISCOUNT_MAX_PCT` = 100, `PREMIUM_MIN_PCT` = 0 (premium/discount gate off)
- `REQUIRE_MAJOR_LIQUIDITY` = False
- `COUNTER_BIAS_MIN_CONFLUENCES` = 0
- `ALLOW_MAJOR_REVERSALS` = False aur `MSS_MAX_AGE_BARS` = 8 pehle se the
- Risk ($25) v8.4 wala hi hai: **sirf DEMO**.

**Structural mashwara (flags se zyada zaroori):**
1. **Account:** cent/micro account (0.001 lot) ya bara balance. Taake $5 risk par strategy ka normal $30-40 SL liya ja sake. Ye sab se bara fix hai.
2. **Entry model:** tight SL wali entries (M5 sniper / sweep extreme ke qareeb) manfi hain. Ya to normal 1.5-2.5 ATR SL rakhein, ya limit entry FVG/OB par 50% retrace ke saath, taake SL chhota ho aur RR bara.
3. **HTF bias:** D1 "pichle din ka candle" bias aur premium/discount ka koi edge nahi. HTF bias ke liye 4H market structure (HH/HL) ya trend ke saath momentum (RVOL>=1.2 displacement) behtar signal hai.
4. **Session:** NY aur Asian, London nahi. Monday kamzor.
5. **Exit:** BE/partial se khaas farq nahi. Time-stop mat lagayein. Runner ko chalne dein.
6. Kam se kam 2-3 mahine DEMO forward test, phir asli paisa.

**Files:**
- `research/signal_study.py` (candidate study)
- `research/signal_study_analyze.py`
- `research/signal_study_results.txt`
- `replay_backtest.py` (profiles r_* / c_* / e_*)
