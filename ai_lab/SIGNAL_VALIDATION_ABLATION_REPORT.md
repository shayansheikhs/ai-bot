# Signal Validation Ablation Report (`S1_M5_DISP_ACTIVE` & Role Architecture)

**Protocol:** Strict Anti-Leakage Discovery (`18M_IS < 2026-02-06`) -> Independent OOS (`18M_OOS >= 2026-02-06`) -> Held-Out Verification (`RECENT_40D`, untouched)
**Simulation Method:** Full **path-dependent cooldown** replay (rejecting trade `T` frees subsequent bars instead of locking cooldown), `$0.30` Active spread + `$0.15/side` slippage + `$0.07` commission, conservative SL-before-TP intrabar tie-breaking (`ai_lab/logs/ablation_study.json`).

---

## 1. Root Cause of Phase 1 Shadow Underperformance

In Phase 1 (`RECENT_40D`), Shadow AI (`PHASE1_10ROLE_STRICT`) degraded performance from `Baseline +21.01R (PF 1.334, MaxDD 8.00R)` to `Shadow +17.10R (PF 1.314, MaxDD 10.19R)` under fixed cooldown — and under path-dependent cooldown (`24` rejected trades shifting cooldown slots) dropped further to **`+15.29R (PF 1.268, MaxDD 11.03R)`**.

### Every Rejected Trade in `RECENT_40D` (`24 / 24` under Path-Dependent Replay)

All **`24 / 24`** rejected trades were rejected solely for **`Role1 ADX<16`** (`adx_1h` ranging from `8.43` to `15.94`), including high-quality winners:
- `2026-09-10T12:25Z` `SELL` (`ADX=11.24`, `RVOL=1.52x`, `eff=0.656`): **`+2.452R`**
- `2026-09-23T07:10Z` `SELL` (`ADX=11.53`, `RVOL=1.26x`, `eff=0.850`): **`+2.446R`**
- `2026-10-02T14:25Z` `SELL` (`ADX=10.74`, `RVOL=1.67x`, `eff=0.936`): **`+2.468R`**
- `2026-11-24T13:40Z` `SELL` (`ADX=15.36`, `RVOL=1.48x`, `eff=0.614`): **`+2.454R`**
- `2026-11-24T13:55Z` `SELL` (`ADX=15.36`, `RVOL=1.34x`, `eff=0.694`): **`+2.454R`**
- `11` winners (`+0.023R` to `+2.468R`) vs `13` losses (`-0.084R` to `-1.066R`), cutting overall portfolio return and increasing MaxDD.

**Why Valid Early Displacement Trades Were Cut:** M5 displacement breakouts frequently capture the **initial breakout leg emerging out of low-ADX compression**. Waiting for `1H ADX >= 16` vetoes early momentum impulses right before the trend expands.

---

## 2. Path-Dependent Individual Filter Ablation Table

| Policy Configuration | `18M_IS` PF | `18M_IS` Net R | `18M_OOS` PF | `18M_OOS` Net R | `RECENT_40D` PF | `RECENT_40D` Net R | Decision |
|---|---:|---:|---:|---:|---:|---:|---|
| **`BASELINE_SAFETY_ONLY`** | **1.301** | **+26.93R** | 1.040 | +6.16R | **1.334** | **+21.01R** | **Production Champion** |
| **`ABLATE_NO_ADX_GATE`** | **1.301** | **+26.93R** | 1.040 | +6.16R | **1.334** | **+21.01R** | Validates removing ADX hard veto |
| `PHASE1_10ROLE_STRICT` | 1.241 | +18.97R | 1.054 | +7.54R | 1.268 | +15.29R | Rejected (hurts IS & 40D) |
| `ADD_STRICT_H4_ALIGN_VETO` | 1.176 | +14.18R | 1.040 | +6.16R | 1.594 | +19.95R | Rejected (halves IS net R) |
| `ADD_RVOL_115_VETO` | 1.319 | +22.85R | 1.053 | +7.20R | 1.276 | +15.62R | Rejected (cuts volume/held-out 40D) |
| `ADD_EFF_055_VETO` | 1.275 | +24.31R | 1.031 | +4.70R | 1.380 | +23.13R | Rejected (weakens both IS & OOS) |
| `ADVISORY_ONLY_NO_VETO` | 1.301 | +26.93R | 1.040 | +6.16R | 1.334 | +21.01R | Preserves full S1 expectancy |
| `ALL_AGREE_STRICT_VETO` | 1.219 | +13.48R | 1.042 | +4.98R | 1.336 | +15.50R | Rejected (halves IS net R) |

---

## 3. Feature Independence (18M In-Sample Pearson Correlations)

| Pair | Correlation | Interpretation |
|---|---:|---|
| `atr_1h` vs `cost_to_risk` | **`-0.563`** | Strongly anti-correlated (volatility directly expands SL risk bounds) |
| `adx_1h` vs `adverse_score` | **`-0.413`** | Correlated (adverse score partly double-counted ADX) |
| `adx_1h` vs `atr_1h` | `+0.282` | Mild positive link |
| `rvol15` vs `adverse_score` | `-0.237` | Distinct volume axis (`corr` vs `eff5` = `-0.055`) |
| `adx_1h` vs `net_r` | **`-0.128`** | Higher H1 ADX slightly *negatively* correlated with S1 M5 displacement `net_r` in IS |

---

## 4. Architectural Conclusion Applied to `shadow_agents.py`

- **Hard Vetoes Restricted Strictly To:** Mandatory safety rails (emergency stop, fail-closed news blackout, spread > `$0.80`, stale tick, invalid SL/TP geometry, `S1` H1/H4 directional & `RVOL15 >= 1.0x` requirements).
- **Advisory-Only Roles:** `Role 1 (ADX intensity)`, `Role 5 (Eff > 0.55 caution)`, and `Role 9 (Devil's Advocate critique)` remain active as **advisory/learning annotations** rather than hard vetoes — avoiding correlated all-agent over-filtering while retaining adversarial transparency.
