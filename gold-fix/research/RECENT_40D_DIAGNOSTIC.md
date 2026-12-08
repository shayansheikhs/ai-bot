# 📊 Fresh 40-Day & 20-Day Diagnostic Report (`2026-10-22` to `2026-12-02`)

## Last 40 Days (Oct 22 - Dec 2)
- **v3.0 E5 Runner (60%@1.5R BE, 40%@2.5R):** `N=45` (`7.9/week`) | `Win=66.7%` | `PF=2.84` | `TotalR=+26.23R` | `MaxDD=2.05R`
  - `DYNAMIC_BREAK_SELL`: `N=6`, `Win=50.0%`, `PF=1.52`, `TotR=+1.59R`
  - `M15_DISP_SELL`: `N=2`, `Win=50.0%`, `PF=1.84`, `TotR=+0.86R`
  - `M5_FAST_SELL`: `N=30`, `Win=70.0%`, `PF=3.33`, `TotR=+18.99R`
  - `STAIR_STEP_SELL`: `N=7`, `Win=71.4%`, `PF=3.34`, `TotR=+4.79R`
  - **Rejection Reasons:** `ACTIVE_TRADE_BUSY: 265`, `4H_NEUTRAL: 149`, `4H_OPPOSITE: 147`, `RVOL<1.2: 115`, `RETRACE_UNFILLED_OR_SL_PREFILL: 25`, `SL>1.65xATR_CHASED: 6`, `ROLLOVER: 5`
- **v3.0 Fixed 1.5R (for 0.01 lot):** `N=58` (`10.2/week`) | `Win=62.1%` | `PF=2.31` | `TotalR=+28.07R` | `MaxDD=4.09R`
  - `DYNAMIC_BREAK_SELL`: `N=7`, `Win=57.1%`, `PF=1.94`, `TotR=+2.86R`
  - `M15_DISP_SELL`: `N=4`, `Win=25.0%`, `PF=0.48`, `TotR=-1.58R`
  - `M5_FAST_SELL`: `N=32`, `Win=68.8%`, `PF=3.25`, `TotR=+20.73R`
  - `STAIR_STEP_SELL`: `N=15`, `Win=60.0%`, `PF=1.99`, `TotR=+6.05R`
## Last 20 Days (Nov 12 - Dec 2)
- **v3.0 E5 Runner (60%@1.5R BE, 40%@2.5R):** `N=26` (`9.1/week`) | `Win=65.4%` | `PF=2.75` | `TotalR=+14.25R` | `MaxDD=1.72R`
  - `DYNAMIC_BREAK_SELL`: `N=3`, `Win=33.3%`, `PF=0.93`, `TotR=-0.15R`
  - `M15_DISP_SELL`: `N=1`, `Win=0.0%`, `PF=0.0`, `TotR=-1.02R`
  - `M5_FAST_SELL`: `N=19`, `Win=68.4%`, `PF=3.23`, `TotR=+11.34R`
  - `STAIR_STEP_SELL`: `N=3`, `Win=100.0%`, `PF=99.0`, `TotR=+4.08R`
  - **Rejection Reasons:** `ACTIVE_TRADE_BUSY: 181`, `4H_OPPOSITE: 81`, `RVOL<1.2: 61`, `4H_NEUTRAL: 36`, `RETRACE_UNFILLED_OR_SL_PREFILL: 12`, `ROLLOVER: 3`, `SL>1.65xATR_CHASED: 2`
- **v3.0 Fixed 1.5R (for 0.01 lot):** `N=35` (`12.2/week`) | `Win=62.9%` | `PF=2.46` | `TotalR=+17.89R` | `MaxDD=2.28R`
  - `DYNAMIC_BREAK_SELL`: `N=3`, `Win=66.7%`, `PF=2.91`, `TotR=+1.95R`
  - `M15_DISP_SELL`: `N=3`, `Win=0.0%`, `PF=0.0`, `TotR=-3.05R`
  - `M5_FAST_SELL`: `N=19`, `Win=68.4%`, `PF=3.51`, `TotR=+12.83R`
  - `STAIR_STEP_SELL`: `N=10`, `Win=70.0%`, `PF=3.03`, `TotR=+6.17R`

## 9-Agent Web Dashboard Audit — Last 20 Days (861 M15 Scans = 1722 Side Evaluations)
- **9-Agent Approved:** `N=9` | `Win=44.4%` | `PF=2.93` | `TotalR=+5.91R`
- **Top Blocking Reasons Across 20 Days:**
  - `ICT Confluence Score < 70`: **1643** times
  - `4H Trend Alignment Mismatch`: **959** times
  - `VWAP Hard Gate Alignment Failed`: **860** times
  - `No 16-bar M15 Liquidity Sweep+Reclaim`: **763** times
  - `Sweep Found But No MSS/CHoCH Yet`: **727** times
  - `Outside ICT Killzone (config.yaml require_killzone=true)`: **598** times
  - `Low RVOL (< 1.2x)`: **448** times
  - `Daily Rollover Window`: **12** times
  - `CHoCH / MSS purana ho chuka hai (9 candles = `: **11** times
  - `CHoCH / MSS purana ho chuka hai (10 candles =`: **9** times
