# BIQUOTE STRATEGY PARITY REPORT

- **Generated (UTC):** `2026-12-03T22:54:53Z`
- **Strategy Evaluated (Frozen):** `v4.1` | `PRODUCTION_CONFIG = SCALPER_ONLY` | `S1_M5_DISP_ACTIVE`
- **Integrity Rule:** Original Dukascopy datasets (`xauusd-m5-recent-40d.csv`, `xauusd-m5-bid-2025-05-01-2026-11-16.csv`) remain completely untouched.

## 1. Biquote Available History vs Requested Multi-Horizon Windows
| Horizon | Availability on Biquote REST | Honest Evidence Status |
|---|---|---|
| **Full Available M5** (~25h rolling) | **288 M5 bars** (`2026-12-02T20:55:00Z` -> `2026-12-03T21:50:00Z`) | **TESTED** |
| **Last 7 / 14 / 30 / 90 Days (M5)** | NOT_SUPPORTED via single Biquote REST snapshot (rolling cap = 288 M5 bars) | **NOT_SUPPORTED directly** (accumulates over time via local disk cache `logs/biquote_cache/xauusd_candles.json`) |
| **H1 (~7 days) / H4 (~41 days)** | 168 H1 bars / 180 H4 bars | Verified for trend & ATR warmup |
| **D1 (~19 months)** | 499 D1 bars (`2025-04-27T00:00:00Z` -> `2026-12-02T00:00:00Z`) | Direct overlap against 18M CSV |

## 2. Historical Provider Parity (Biquote OTC vs Dukascopy Historical Archive)
- **D1 Overlap (`480` matched days: `2025-05-01T00:00:00Z` -> `2026-11-15T00:00:00Z`):** Mean Abs Close Diff = **`$0.61`**, Median = **`$0.31`**, Max = **`$15.715`**.
- **H4 Overlap (`96` matched 4H bars: `2026-10-23T16:00:00Z` -> `2026-11-15T20:00:00Z`):** Mean Abs Close Diff = **`$0.357`**, Median = **`$0.329`**.
- **Volume Scale Difference:** Biquote `tickVolume` vs Dukascopy CSV lot volume median ratio = **`6140.9x`**. Self-normalized **RVOL** (`bar / 20-bar mean`) cancels absolute unit scale differences across providers cleanly!
- *Note on Broker Price Basis:* Biquote `XAUUSD` (`ScoreCM.com` mid) vs Dukascopy (`BID`-only spot CSV) naturally exhibits small bid/mid & broker quote basis differences; no cross-broker candle mixing is permitted.

## 3. Frozen `S1_M5_DISP_ACTIVE` Simulation on Available Biquote M5 History (`288` Closed Bars)
- **Signals Generated:** `6` (over ~25h rolling M5 window ending `2026-12-03T21:50:00Z`; realistic $0.30 spread + $0.07 commission + causal SL-before-TP assumption).
- **Existing Frozen Baseline (Kept Separate — Dukascopy 18M + 40D Archive):** `626` filled trades, `47.0%` win rate, PF `1.21`, Net `+71.45R`, MaxDD `22.84R`.
```json
[
  {
    "bar_utc": "2026-12-03T01:50:00Z",
    "side": "BUY",
    "entry": 3653.75,
    "sl": 3638.55,
    "tp1": 3676.55,
    "status": "EXPIRED",
    "r_realized": 0.0
  },
  {
    "bar_utc": "2026-12-03T02:45:00Z",
    "side": "BUY",
    "entry": 3669.69,
    "sl": 3654.41,
    "tp1": 3692.61,
    "status": "LOSS_SL",
    "r_realized": -1.024
  },
  {
    "bar_utc": "2026-12-03T06:15:00Z",
    "side": "BUY",
    "entry": 3655.69,
    "sl": 3643.95,
    "tp1": 3673.3,
    "status": "EXPIRED",
    "r_realized": 0.0
  },
  {
    "bar_utc": "2026-12-03T10:50:00Z",
    "side": "BUY",
    "entry": 3733.11,
    "sl": 3711.87,
    "tp1": 3764.97,
    "status": "WIN_TP1",
    "r_realized": 1.483
  },
  {
    "bar_utc": "2026-12-03T11:10:00Z",
    "side": "BUY",
    "entry": 3738.73,
    "sl": 3721.41,
    "tp1": 3764.71,
    "status": "LOSS_SL",
    "r_realized": -1.021
  },
  {
    "bar_utc": "2026-12-03T12:15:00Z",
    "side": "BUY",
    "entry": 3740.62,
    "sl": 3723.63,
    "tp1": 3766.11,
    "status": "EXPIRED",
    "r_realized": 0.0
  }
]
```
