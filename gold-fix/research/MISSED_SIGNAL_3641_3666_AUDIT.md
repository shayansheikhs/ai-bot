# Chronological Missed-Signal Audit — Dec 2–3, 2026 (`$3641 -> $3666.51`)

## Data Availability
- Actual Dukascopy Closed Bars Retrieved: `{'M1': 1000, 'M5': 1000, 'M15': 800, 'H1': 600, 'H4': 350, 'D1': 120}` (Strictly causal slicing: zero future candles visible at each scan timestamp).

## Chronological Step-by-Step Audit (`M15` Close Evaluations)
| PKT Time | Bid/Ask | H4 Legacy -> 7-Tier | Regime | RVOL15 | Chart Bull OBs | Zone Audit | Buy Score | Scalper S1 Eval | Transition |
|---|---|---|---:|---:|---:|---|---:|---|---|
| 2026-12-02 21:45 PKT | 3641.57/3641.87 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.9x | 4 | Actionable FVG [$3630.89-$3631.26] confirmed retest | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-02 22:00 PKT | 3645.68/3645.99 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.75x | 4 | Actionable FVG [$3630.89-$3631.26] confirmed retest | 20/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-02 22:15 PKT | 3639.89/3640.2 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.74x | 4 | Actionable FVG [$3630.89-$3631.26] confirmed retest | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-02 22:30 PKT | 3645.55/3645.85 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.59x | 4 | Actionable OB [$3639.45-$3644.21] confirmed retest | 20/100 | M5 +$3.27: RVOL15=0.59x < 1.0x, body=$3.27 < min | WAITING FOR CONFIRMATION |
| 2026-12-02 22:45 PKT | 3651.53/3651.83 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.68x | 4 | Actionable OB [$3639.07-$3645.86] confirmed retest | 20/100 | M5 +$3.65: RVOL15=0.59x < 1.0x, body=$3.65 < min | WAITING FOR CONFIRMATION |
| 2026-12-02 23:00 PKT | 3654.41/3654.72 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.63x | 5 | 39 chart zone(s) found — top OB rejected: Chart OB [$3639.07-$3645.86] awaiting pullback retest (0.66x ATR away) | 20/100 | M5 +$3.82: RVOL15=0.63x < 1.0x, body=$3.82 < min | WAITING FOR CONFIRMATION |
| 2026-12-02 23:15 PKT | 3653.93/3654.24 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.59x | 5 | 39 chart zone(s) found — top OB rejected: Chart OB [$3639.07-$3645.86] awaiting pullback retest (0.64x ATR away) | 20/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-02 23:30 PKT | 3652.38/3652.68 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.6x | 5 | Actionable FVG [$3630.89-$3631.26] confirmed retest | 20/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-02 23:45 PKT | 3654.36/3654.66 | NEUTRAL -> EMERGING_BULL | WEAK_TREND | 0.61x | 5 | Actionable OB [$3651.53-$3654.57] confirmed retest | 15/100 | M5 +$2.81: RVOL15=0.6x < 1.0x, body=$2.81 < min | WAITING FOR CONFIRMATION |
| 2026-12-03 00:00 PKT | 3653.62/3653.93 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.48x | 5 | Actionable OB [$3650.36-$3654.09] confirmed retest | 15/100 | M5 +$2.92: RVOL15=0.61x < 1.0x, body=$2.92 < min | WAITING FOR CONFIRMATION |
| 2026-12-03 00:15 PKT | 3660.89/3661.2 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.63x | 6 | Actionable OB [$3650.36-$3654.09] confirmed retest | 15/100 | M5 +$3.35: RVOL15=0.48x < 1.0x, body=$3.35 < min; M5 +$2.91: RVOL15=0.48x < 1.0x, body=$2.91 < min | WAITING FOR CONFIRMATION |
| 2026-12-03 00:30 PKT | 3663.65/3663.95 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.63x | 6 | 39 chart zone(s) found — top OB rejected: Chart OB [$3650.88-$3654.55] awaiting pullback retest (0.64x ATR away) | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-03 00:45 PKT | 3661.63/3661.93 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.53x | 6 | 39 chart zone(s) found — top OB rejected: Chart OB [$3650.88-$3654.55] awaiting pullback retest (0.52x ATR away) | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-03 01:00 PKT | 3662.44/3662.74 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.57x | 6 | Actionable FVG [$3655.93-$3660.53] confirmed retest | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
| 2026-12-03 01:15 PKT | 3665.19/3665.49 | NEUTRAL -> EMERGING_BULL | STRONG_BULL_TREND | 0.64x | 6 | Actionable OB [$3661.43-$3663.8] confirmed retest | 15/100 | No M5 disp >=$2.5 | WAITING FOR CONFIRMATION |
