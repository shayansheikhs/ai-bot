# Track A Zero-Signal Forensic Audit & Clean Non-Mocked Replay

## Root-Cause Findings (Why Previous Production Backtest Reported 0 Track A Signals)
1. **Replay Tick Freshness Bug (`age_sec` omitted):** In the prior `research/full_production_bot_backtest.py`, `FastReplaySource.get_tick()` returned `{"bid", "ask", "time"}` without `age_sec`. `agent_4_quant_risk.py:27-30` enforces `if age is None or age > cfg.MAX_TICK_AGE_SEC: return fail_closed`, causing **100.0% of all `tradable` Track A setups (`"Tick purana hai (Nones)"`)** to fail closed with `risk_pass=False`!
2. **Signal Plan Key Mismatch (`agent_4` vs `swing_plan`):** `gold_coordinator.audit_trade_setup()` returns verified entry/SL/TP/order_type fields inside `r["agent_4"]` rather than `r["swing_plan"]` (`None`), so any caller checking only `r.get("swing_plan")` discarded 100% of approved Track A signals!
3. **Secondary Production Bottlenecks on Tradable Setups:** Even after fixing `age_sec=0.0` and `agent_4` extraction, genuine Track A bottlenecks remain strict reversal conjunction requirements (M15 sweep+reclaim + MSS + FVG/OB retest), `Confluence Score < 75`, `VWAP alignment`, `Liquidity Runway < 1.2R`, minimum `0.01`-lot risk cap on wide swings, and `RETEST_PENDING` transitions.
4. **Section 2 Anti-Mocking Verification (`NO Artificial Approval`):** Every scan below executed genuine `gold_coordinator.audit_trade_setup()` with `ENFORCE_STRATEGY_SELECTOR=True`, zero mocks, zero forced `SELECT`, zero bypassed confirmation states, and zero bypassed risk gates. (Mocked `bull_setup` unit tests remain strictly inside `test_audit_remediation.py` and never contaminate backtest metrics.)

## Dataset: `RECENT_40D` (`xauusd-m5-recent-40d.csv`)
- **Date Range:** `2026-08-02 22:00 UTC` -> `2026-12-01 21:00 UTC` (`121.0` calendar days; `75.7` post-warmup days tested from `2026-09-17 03:55 UTC`; `>72h` gaps: `[]`)
- **Non-Weekend M15 Steps:** `4866` | **Total BUY+SELL Side Evaluations:** `9732` | **Clean Genuine Approved Signals (NO Mocks):** `34`

### Sequential Coordinator Gate Funnel (Candidates Reaching Each Gate in Production Order)
| Gate | Reaching | Passing | Failing | Fail % | BUY Fail | SELL Fail |
|---|---:|---:|---:|---:|---:|---:|
| 1. Valid Market Data (`data_ok`) | 9732 | 9732 | 0 | 0.0% | 0 | 0 |
| 2. Higher Timeframe 4H Bias (`trend_ok`) | 9732 | 3810 | 5922 | 60.85% | 4866 | 1056 |
| 3. Market Regime != `HIGH_VOLATILITY` & Session/News | 3810 | 3688 | 122 | 3.2% | 0 | 122 |
| 4. Liquidity Sweep + Reclaim Confirmed | 3688 | 1822 | 1866 | 50.6% | 0 | 1866 |
| 5. MSS / CHoCH Confirmed | 1822 | 594 | 1228 | 67.4% | 0 | 1228 |
| 6. Displacement Confirmed | 594 | 467 | 127 | 21.38% | 0 | 127 |
| 7. FVG or Order Block Detected | 467 | 467 | 0 | 0.0% | 0 | 0 |
| 8. Actual Retest Touched | 467 | 456 | 11 | 2.36% | 0 | 11 |
| 9. Liquidity Runway >= Min R | 456 | 191 | 265 | 58.11% | 0 | 265 |
| 10. Confluence Score >= Threshold | 191 | 177 | 14 | 7.33% | 0 | 14 |
| 11. Quant Risk / Lot / Net R:R (`Agent 4`) | 177 | 161 | 16 | 9.04% | 0 | 16 |
| 12. Mandatory Strategy Selector == `SELECT` | 161 | 161 | 0 | 0.0% | 0 | 0 |
| 13. 10-State Confirmation (`ENTRY_CONFIRMED` / `SIGNAL_ACTIVE`) | 161 | 131 | 30 | 18.63% | 0 | 30 |
| 14. Final Approval (`approved=True`) | 131 | 34 | 97 | 74.05% | 0 | 97 |

### Independent Pass/Fail Rates Across All Scans & Top Rejection Reasons
| Gate | Passed (Indep.) | Failed (Indep.) | Fail % | BUY Fail | SELL Fail | Top Rejection Reason |
|---|---:|---:|---:|---:|---:|---|
| Total Side Scans | 9732 | 0 | 0.0% | 0 | 0 | -- |
| Valid Market Data (data_ok) | 9732 | 0 | 0.0% | 0 | 0 | -- |
| HTF 4H Bias Alignment (trend_ok) | 3810 | 5922 | 60.85% | 4866 | 1056 | `4H=BEAR vs BUY` (3810) |
| Market Regime != HIGH_VOLATILITY | 9488 | 244 | 2.51% | 122 | 122 | `Regime=HIGH_VOLATILITY / Agent1` (244) |
| 15M Liquidity Sweep Detected | 5369 | 4363 | 44.83% | 2009 | 2354 | -- |
| Liquidity Sweep + Reclaim Confirmed | 5369 | 4363 | 44.83% | 2009 | 2354 | `Pichli 16 closed 15m candles mein liquidity sweep+reclaim nahi` (4363) |
| MSS / CHoCH Confirmed | 1147 | 8585 | 88.21% | 4430 | 4155 | `Sweep nahi, isliye CHoCH / MSS nahi` (4363) |
| BOS Confirmed (Independent) | 408 | 9324 | 95.81% | 4794 | 4530 | -- |
| Displacement Confirmed (Candle/FVG) | 1013 | 8719 | 89.59% | 4441 | 4278 | -- |
| FVG Detected | 2123 | 7609 | 78.19% | 3797 | 3812 | -- |
| Order Block Detected | 5369 | 4363 | 44.83% | 2009 | 2354 | -- |
| Actual FVG/OB Retest Touched | 8427 | 1305 | 13.41% | 984 | 321 | `27 chart zone(s) found — top OB rejected: OB invalidated/broken past f` (94) |
| Liquidity Runway >= Min R | 5773 | 3959 | 40.68% | 1865 | 2094 | `Runway=0.27R < min` (56) |
| Confluence Score >= Threshold | 392 | 9340 | 95.97% | 4865 | 4475 | `Score=15/100 < 75` (809) |
| Risk / Lot / Net R:R Validated (Agent 4) | 5233 | 4499 | 46.23% | 2080 | 2419 | `Agent 3 se structure levels nahi mile` (4363) |
| Mandatory Strategy Selector == SELECT | 7376 | 2356 | 24.21% | 1178 | 1178 | `Higher timeframe bias is NEUTRAL (trend alignment required)` (2112) |
| 10-State Machine ENTRY_CONFIRMED/SIGNAL_ACTIVE | 181 | 9551 | 98.14% | 4866 | 4685 | `SM10=EXPIRED` (4382) |
| Final Coordinator Approved | 34 | 9698 | 99.65% | 4866 | 4832 | `4H trend BEAR - BUY ke mutabiq nahi` (3810) |

## Dataset: `HISTORICAL_18M` (`xauusd-m5-bid-2025-05-01-2026-11-16.csv`)
- **Date Range:** `2025-05-01 00:00 UTC` -> `2026-11-15 23:55 UTC` (`564.0` calendar days; `516.8` post-warmup days tested from `2025-06-17 03:55 UTC`; `>72h` gaps: `[73.1]`)
- **Non-Weekend M15 Steps:** `33144` | **Total BUY+SELL Side Evaluations:** `66288` | **Clean Genuine Approved Signals (NO Mocks):** `190`

### Sequential Coordinator Gate Funnel (Candidates Reaching Each Gate in Production Order)
| Gate | Reaching | Passing | Failing | Fail % | BUY Fail | SELL Fail |
|---|---:|---:|---:|---:|---:|---:|
| 1. Valid Market Data (`data_ok`) | 66288 | 66288 | 0 | 0.0% | 0 | 0 |
| 2. Higher Timeframe 4H Bias (`trend_ok`) | 66288 | 21698 | 44590 | 67.27% | 20219 | 24371 |
| 3. Market Regime != `HIGH_VOLATILITY` & Session/News | 21698 | 20471 | 1227 | 5.65% | 765 | 462 |
| 4. Liquidity Sweep + Reclaim Confirmed | 20471 | 10183 | 10288 | 50.26% | 6214 | 4074 |
| 5. MSS / CHoCH Confirmed | 10183 | 3160 | 7023 | 68.97% | 4099 | 2924 |
| 6. Displacement Confirmed | 3160 | 2367 | 793 | 25.09% | 463 | 330 |
| 7. FVG or Order Block Detected | 2367 | 2367 | 0 | 0.0% | 0 | 0 |
| 8. Actual Retest Touched | 2367 | 2277 | 90 | 3.8% | 44 | 46 |
| 9. Liquidity Runway >= Min R | 2277 | 968 | 1309 | 57.49% | 812 | 497 |
| 10. Confluence Score >= Threshold | 968 | 888 | 80 | 8.26% | 45 | 35 |
| 11. Quant Risk / Lot / Net R:R (`Agent 4`) | 888 | 802 | 86 | 9.68% | 42 | 44 |
| 12. Mandatory Strategy Selector == `SELECT` | 802 | 802 | 0 | 0.0% | 0 | 0 |
| 13. 10-State Confirmation (`ENTRY_CONFIRMED` / `SIGNAL_ACTIVE`) | 802 | 694 | 108 | 13.47% | 46 | 62 |
| 14. Final Approval (`approved=True`) | 694 | 188 | 506 | 72.91% | 285 | 221 |

### Independent Pass/Fail Rates Across All Scans & Top Rejection Reasons
| Gate | Passed (Indep.) | Failed (Indep.) | Fail % | BUY Fail | SELL Fail | Top Rejection Reason |
|---|---:|---:|---:|---:|---:|---|
| Total Side Scans | 66288 | 0 | 0.0% | 0 | 0 | -- |
| Valid Market Data (data_ok) | 66288 | 0 | 0.0% | 0 | 0 | -- |
| HTF 4H Bias Alignment (trend_ok) | 21698 | 44590 | 67.27% | 20219 | 24371 | `4H=BULL vs SELL` (12925) |
| Market Regime != HIGH_VOLATILITY | 62434 | 3854 | 5.81% | 1927 | 1927 | `Regime=HIGH_VOLATILITY / Agent1` (3854) |
| 15M Liquidity Sweep Detected | 35705 | 30583 | 46.14% | 15595 | 14988 | -- |
| Liquidity Sweep + Reclaim Confirmed | 35705 | 30583 | 46.14% | 15595 | 14988 | `Pichli 16 closed 15m candles mein liquidity sweep+reclaim nahi` (30583) |
| MSS / CHoCH Confirmed | 6863 | 59425 | 89.65% | 29597 | 29828 | `Sweep nahi, isliye CHoCH / MSS nahi` (30583) |
| BOS Confirmed (Independent) | 2261 | 64027 | 96.59% | 31838 | 32189 | -- |
| Displacement Confirmed (Candle/FVG) | 5979 | 60309 | 90.98% | 30061 | 30248 | -- |
| FVG Detected | 13173 | 53115 | 80.13% | 26422 | 26693 | -- |
| Order Block Detected | 35702 | 30586 | 46.14% | 15595 | 14991 | -- |
| Actual FVG/OB Retest Touched | 57028 | 9260 | 13.97% | 4036 | 5224 | `25 chart zone(s) found — top OB rejected: OB invalidated/broken past f` (433) |
| Liquidity Runway >= Min R | 38328 | 27960 | 42.18% | 14806 | 13154 | `Runway=0.02R < min` (354) |
| Confluence Score >= Threshold | 2072 | 64216 | 96.87% | 31955 | 32261 | `Score=15/100 < 75` (6258) |
| Risk / Lot / Net R:R Validated (Agent 4) | 33423 | 32865 | 49.58% | 16806 | 16059 | `Agent 3 se structure levels nahi mile` (30583) |
| Mandatory Strategy Selector == SELECT | 40942 | 25346 | 38.24% | 12673 | 12673 | `Higher timeframe bias is NEUTRAL (trend alignment required)` (21492) |
| 10-State Machine ENTRY_CONFIRMED/SIGNAL_ACTIVE | 980 | 65308 | 98.52% | 32587 | 32721 | `SM10=EXPIRED` (32240) |
| Final Coordinator Approved | 190 | 66098 | 99.71% | 33034 | 33064 | `4H trend BULL - SELL ke mutabiq nahi` (12925) |

