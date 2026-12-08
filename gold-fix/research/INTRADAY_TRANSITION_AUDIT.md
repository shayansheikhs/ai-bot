# Intraday Transition (`INTRADAY_TRANSITION`) Zero-Trade Forensic Audit

## Exact Root Cause of Previous Zero Trades
- **Bug Found in `agent_3_smc_structure.py` (`evaluate_intraday_transition_setup`, line 1548 & `classify_h4_trend_7tier`, lines 1359–1360):**
  `detect_swings()` emits swing objects with `{"type": "SWING_LOW", "kind": "low"}` / `{"type": "SWING_HIGH", "kind": "high"}`.
  The previous production code filtered `if s["type"] == ("low" if side == "BUY" else "high")`, returning **`[]` (empty list) on 100.0% of historical bars** -> `Confirmed HL (for BUY) / LH (for SELL) pending on M15` killed **every single candidate**.
- **Fix Applied:** Updated both functions to check `s.get("kind") == "low"/"high"` OR `s.get("type") == "SWING_LOW"/"SWING_HIGH"`.

## Post-Fix Chronological & Independent Filter Funnel (`HISTORICAL_18M`: 33142 M15 Evaluations)
| Filter Stage | Independent Pass | Independent % | Sequential Reaching | Sequential Pass | Sequential Pass % |
|---|---:|---:|---:|---:|---:|
| 1. H4 Neutral / Emerging Classification | 11222 | 33.86% | 33142 | 11222 | 33.86% |
| 2. H1/M15 Structure Transition | 23034 | 69.5% | 11222 | 7616 | 67.87% |
| 3. M15 HL / LH Sequence (Fixed Swing Matching) | 19527 | 58.92% | 7616 | 4808 | 63.13% |
| 4. FVG / Order Block Zone Detected | 32908 | 99.29% | 4808 | 4802 | 99.88% |
| 5. Zone Retest / Interaction | 25155 | 75.9% | 4802 | 4170 | 86.84% |
| 6. M5/M15 Displacement Confirmation | 18190 | 54.89% | 4170 | 2247 | 53.88% |
| 7. Risk / SL within [0.50-1.65x ATR] | 18929 | 57.11% | 2247 | 1431 | 63.68% |

## Post-Fix Historical Backtest Performance (`HISTORICAL_18M`, Modeled Friction)
- **Post-Fix All Transitions:** `N=332` | Win=`41.3%` | PF=`0.95` | Exp=`-0.028R` | MaxDD=`25.59R` | Net=`-9.18R`
- **Post-Fix with `RVOL >= 1.0x`:** `N=177` | Win=`39.5%` | PF=`0.87` | Exp=`-0.080R` | MaxDD=`17.75R` | Net=`-14.21R`
- Conclusion: Keeping `INTRADAY_TRANSITION` **RESEARCH-ONLY** unless frozen OOS validation in `multi_strategy_research_suite.py` meets all promotion thresholds.
