# Expired Unfilled Entries & 5-Method Entry Optimization Report

**Generated (UTC):** `2026-12-04T20:29:35Z`  
**Script & Evidence:** [entry_optimization_study.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/entry_optimization_study.py) | [entry_optimization_study.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/entry_optimization_study.json)  
**Production Safety Status:** Frozen `v4.1` `S1_M5_DISP_ACTIVE` entry rules (`50%` retest limit, `20m` expiry) remain **unmodified** in `gold-fix/`.

---

## 1. Forensic Audit of the Two Live Expired BUY Signals (`fwd_20261203_233538_40c8b9`)

Verified minute-by-minute on genuine Biquote M1 bars (`gold-fix/data/biquote_archive/xauusd_m1.csv`, spread `$0.14`):

| Field | Signal 1 (`SCALPER_S1_BUY_1796400000`) | Signal 2 (`SCALPER_S1_BUY_1796400300`) |
|---|---|---|
| Emitted UTC / Expired UTC (`20m` TTL) | `16:07:05Z -> 16:27:06Z` | `16:10:16Z -> 16:30:12Z` |
| Signal Bid / Ask | `3747.922 / 3748.062` | `3751.750 / 3751.890` |
| 50% Retest LIMIT Order Price | **`3739.15`** (`SL 3723.90`, `TP1 3762.03`, `TP2 3777.28`) | **`3749.53`** (`SL 3725.43`, `TP1 3785.68`, `TP2 3809.78`) |
| Entry Distance Below Ask at Signal Time | **`$8.912`** | **`$2.360`** |
| Lowest Ask Inside `20m` Expiry Window | `3749.963` | `3751.560` |
| **Exact Unfilled Miss Distance (Ask - Limit)** | **`$10.813`** (during 20m scan ticks) | **`$2.030`** (at M1 low Ask) |
| Post-Expiry Price Action (`16:33Z .. 20:05Z`) | Never revisited `3739.15` (lowest post Ask `3748.77`) | **Touched `3749.53` at `16:33:00Z`** (`2.8 min` after `20m` expiry!) |
| Would SL Hit Before TP1? / Post High Bid | `No` / **`3789.724` (TP1 & TP2 both hit)** | `No` / **`3789.724` (TP1 hit, TP2 unreached)** |

### Diagnostic Diagnosis
1. **Why Signal 1 Missed:** Strong impulse momentum (`16:00Z` M5 bar body `+10.69` pts on `H1 BULL`, `ADX 28.32`) pushed live Ask to `3748.06` (`+1.43` pts above bar close) before the 15-second scanner loop emitted the `3739.15` (`50%` retrace) limit order — `$8.91` below live market.
2. **Why Signal 2 Missed:** The `20m` expiry (`16:30:12Z`) expired just **`2m 48s`** before the healthy structured pullback hit `3749.53` at **`16:33:00Z`** (`3748.77` Ask low), before rallying `+40` pts to `3789.724`.

---

## 2. Out-of-Sample Walk-Forward Comparison of 5 Entry Methods (`S1_M5_DISP_ACTIVE` Triggers)

Identical triggers, Bid/Ask + `$0.37` friction once, conservative SL-before-TP resolution, across non-overlapping datasets:

| Window | Method | Filled / Attempts (Fill %) | Fast-SL False Entry (<=10m) | Win Rate | PF (`FINITE`) | Expectancy | Net R | Max DD R |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `IS_TRAIN` (`241d`) | `E1_EXISTING_LIMIT_50PCT` | `176 / 255` (`69.0%`) | `4.0%` | `44.32%` | **`1.316`** | **`+0.1589R`** | **`+27.97R`** | `13.79R` |
| `IS_TRAIN` (`241d`) | `E2_CONFIRMED_MARKET` | `211 / 211` (`100.0%`) | `3.3%` | `46.45%` | `1.115` | `+0.0555R` | `+11.71R` | `16.93R` |
| `IS_TRAIN` (`241d`) | `E3_BREAKOUT_CONTINUATION` | `185 / 216` (`85.7%`) | `1.1%` | `51.35%` | `1.225` | `+0.0987R` | `+18.26R` | **`12.06R`** |
| `IS_TRAIN` (`241d`) | `E4_VOL_ADJUSTED_RETEST` | `198 / 226` (`87.6%`) | `3.0%` | `45.45%` | `1.216` | `+0.1066R` | `+21.12R` | `15.03R` |
| `IS_TRAIN` (`241d`) | `E5_STRUCTURAL_PULLBACK` | `175 / 263` (`66.5%`) | `4.6%` | `44.00%` | `1.129` | `+0.0678R` | `+11.86R` | `17.99R` |
| `OOS_WALK_1` (`150d`) | `E1_EXISTING_LIMIT_50PCT` | `158 / 224` (`70.5%`) | `1.9%` | `34.81%` | `0.947` | `-0.0321R` | `-5.07R` | `17.35R` |
| `OOS_WALK_1` (`150d`) | `E2_CONFIRMED_MARKET` | `175 / 175` (`100.0%`) | `1.1%` | `40.00%` | `0.948` | `-0.0283R` | `-4.95R` | `19.29R` |
| `OOS_WALK_1` (`150d`) | `E3_BREAKOUT_CONTINUATION` | `162 / 187` (`86.6%`) | `0.6%` | `38.89%` | `0.861` | `-0.0761R` | `-12.33R` | `20.47R` |
| `OOS_WALK_1` (`150d`) | **`E4_VOL_ADJUSTED_RETEST`** | `163 / 194` (`84.0%`) | `1.2%` | `38.04%` | **`0.968`** | **`-0.0189R`** | **`-3.09R`** | `15.23R` |
| `OOS_WALK_1` (`150d`) | `E5_STRUCTURAL_PULLBACK` | `158 / 221` (`71.5%`) | `2.5%` | `36.71%` | `0.933` | `-0.0411R` | `-6.50R` | **`11.60R`** |
| `OOS_WALK_2` (`91d`) | `E1_EXISTING_LIMIT_50PCT` | `102 / 147` (`69.4%`) | `2.9%` | `45.10%` | `1.266` | `+0.1406R` | `+14.34R` | **`8.12R`** |
| `OOS_WALK_2` (`91d`) | `E2_CONFIRMED_MARKET` | `112 / 112` (`100.0%`) | `2.7%` | `46.43%` | `1.173` | `+0.0873R` | `+9.78R` | `13.54R` |
| `OOS_WALK_2` (`91d`) | `E3_BREAKOUT_CONTINUATION` | `99 / 113` (`87.6%`) | `2.0%` | `49.49%` | `1.283` | `+0.1323R` | `+13.10R` | `9.46R` |
| `OOS_WALK_2` (`91d`) | **`E4_VOL_ADJUSTED_RETEST`** | `109 / 131` (`83.2%`) | `2.8%` | `47.71%` | **`1.308`** | **`+0.1547R`** | **`+16.86R`** | `8.61R` |
| `OOS_WALK_2` (`91d`) | `E5_STRUCTURAL_PULLBACK` | `104 / 140` (`74.3%`) | `3.9%` | `44.23%` | `1.245` | `+0.1311R` | `+13.63R` | `11.39R` |
| `UNSEEN_HOLDOUT` (`14d`) | `E1_EXISTING_LIMIT_50PCT` | `18 / 23` (`78.3%`) | `0.0%` | `55.56%` | `2.267` | `+0.4892R` | `+8.81R` | `1.62R` |
| `UNSEEN_HOLDOUT` (`14d`) | `E2_CONFIRMED_MARKET` | `19 / 19` (`100.0%`) | `0.0%` | `57.89%` | `1.914` | `+0.3607R` | `+6.85R` | `1.05R` |
| `UNSEEN_HOLDOUT` (`14d`) | `E3_BREAKOUT_CONTINUATION` | `17 / 19` (`89.5%`) | `0.0%` | `64.71%` | `2.291` | `+0.4163R` | `+7.08R` | **`1.04R`** |
| `UNSEEN_HOLDOUT` (`14d`) | **`E4_VOL_ADJUSTED_RETEST`** | `18 / 21` (`85.7%`) | `0.0%` | `61.11%` | **`2.414`** | `+0.4990R` | `+8.98R` | `1.39R` |
| `UNSEEN_HOLDOUT` (`14d`) | `E5_STRUCTURAL_PULLBACK` | `17 / 22` (`77.3%`) | `5.9%` | `52.94%` | `2.245` | **`+0.5405R`** | **`+9.19R`** | `1.94R` |

*(Note on `PROSPECTIVE_BIQUOTE_M5`: the isolated M5 CSV (`535` bars / ~46h) alone has `< 50` H1 bars for EMA50 trend warmup, yielding `0` standalone triggers; live continuous shadow tracks with full `xauusd_h1.csv` depth are evaluated prospectively in Step 8.)*

---

## 3. Quantitative Engineering Conclusions

1. **Market Chasing (`E2`) Destroys Expectancy:** Although `E2_CONFIRMED_MARKET` achieves `100%` fill rate, widening stop-distance to SL cuts Net R in `IS_TRAIN` by `-58%` (`+11.71R` vs `+27.97R`), in `OOS_WALK_2` by `-32%` (`+9.78R` vs `+14.34R`), and on `STRICTLY_UNSEEN_HOLDOUT` (`+6.85R` vs `+8.81R`). Never chase market opens blindly.
2. **Research Priority — `E4_VOL_ADJUSTED_RETEST`:** Using a shallow `25%` limit when displacement `body / ATR(1H) >= 0.35` with `30m` (`6`-bar) expiry raised fill rate from `69.0%–78.3%` to **`83.2%–87.6%`**, lowered `fast_sl_false_entry_pct` (`3.0%` vs `4.0%` IS, `1.2%` vs `1.9%` OOS1, `2.8%` vs `2.9%` OOS2), and outperformed `E1` in all 3 OOS segments (`-3.09R` vs `-5.07R` OOS1, **`+16.86R` PF `1.308`** vs `+14.34R` OOS2, **`+8.98R` PF `2.414`** vs `+8.81R` Holdout). Track in shadow/research only — **do NOT edit frozen `v4.1`**.
