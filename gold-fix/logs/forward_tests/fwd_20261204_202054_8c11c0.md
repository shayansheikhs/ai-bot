# Forward Test Report: `fwd_20261204_202054_8c11c0`

- **Status:** `RUNNING` (`completion_verdict=INCOMPLETE_DURATION_NOT_MET`) | **Production Config:** `SCALPER_ONLY` (`PRODUCTION` | Actionable: `S1_M5_DISP_ACTIVE` | Version: `v4.1`)
- **Provider & Source Class:** `biquote` / `VERIFIED_BIQUOTE_LIVE` (`is_simulated=False`, `account_id=BIQUOTE_PAPER_XAUUSD`)
- **Real-Money Execution:** `DISABLED` (`AUTO_EXEC_ALLOW_REAL_ACCOUNT = False` — Paper Simulation Only)
- **Window (UTC):** `2026-12-04T20:20:54Z` -> `2026-12-04T21:58:47Z` | Target Duration: `1440 min` | Wall-Clock: `97.88 min` | Market-Active: `97.94 min` | Verified-Observation: `97.94 min` (Suspend/Outage Events=`0`)
- **Scans & Decisions:** Total=`376` (Active=`376`, DataQualityBlocks=`0`) | **BUY:** `0` | **SELL:** `0` | **WAIT:** `376` | **Unique Signals:** `0` | **Duplicates Blocked:** `0`
- **Signal & Trade Lifecycle:** Fills=`0` | Closed=`0` (TP1=`0`, TP2=`0`, SL=`0`, BE=`0`) | Unfilled=`0` (Expired=`0`, Invalidated=`0`) | Ambiguous=`0` | Connection Gaps=`0`
- **Performance Summary:** INSUFFICIENT DATA (`0` closed trades yet — win rate, loss rate, profit factor, expectancy, and drawdown cannot be meaningfully computed)

## API Uptime, Latency, Spread & Freshness Telemetry
- **API Uptime:** `96.88%` (`rest_requests=963`, `rest_failures=30`, `rate_limit_hits=0`)
- **Transport / Stream State:** `BIQUOTE_STREAMING` / `BIQUOTE_STREAMING` | Reconnects=`4` | Last Latency=`284.58 ms`
- **Observed Spread (USD):** Avg=`$0.14` | Max=`$0.154`
- **Observed Quote Age (sec):** Avg=`1.59s` | Max=`48.46s`

## Top Observed Entry Rejection Reasons
- `376x`: BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 186)

## Missed Significant Moves & Avoided Setups
- Total Missed Move Events Logged: `0` | False Signals (SL Losses): `0`

## Latest Observed Market Structure & Indicators
- **Time (UTC / PKT):** `2026-12-04T21:58:47Z` / `2026-12-05 02:58:47 PKT` | Bid=`3794.644` Ask=`3794.798` Spread=`$0.154`
- **Regime:** `STRONG_BULL_TREND` | 4H=`None` | 1H=`None` | ATR(1H)=`None` | RVOL(15m)=`None`
- **SMC Features:** SweepReclaimed=`False` | MSS=`False` | FVG=`None` | OB=`None`

## Permanent 7-Timeframe Historical Candle Archive (`desk.db` + `data/biquote_archive/`)
| Timeframe | Archived Closed Bars | Oldest Closed (UTC) | Newest Closed (UTC) |
|---|---:|---|---|
| `M1` | 1009 | `2026-12-03T17:33:00Z` | `2026-12-04T21:53:00Z` |
| `M5` | 556 | `2026-12-02T21:35:00Z` | `2026-12-04T21:50:00Z` |
| `M15` | 281 | `2026-12-01T20:30:00Z` | `2026-12-04T21:30:00Z` |
| `M30` | 236 | `2026-11-27T16:30:00Z` | `2026-12-04T21:00:00Z` |
| `H1` | 190 | `2026-11-24T09:00:00Z` | `2026-12-04T20:00:00Z` |
| `H4` | 186 | `2026-10-23T16:00:00Z` | `2026-12-04T16:00:00Z` |
| `D1` | 500 | `2025-04-27T00:00:00Z` | `2026-12-03T00:00:00Z` |

## Breakdown by Strategy
| Strategy | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |
|---|---:|---:|---:|---:|---:|---:|

## Breakdown by Session
| Session | N | Win% | PF | Exp(R) | MaxDD(R) | Net R |
|---|---:|---:|---:|---:|---:|---:|

## Observations-Only Notes & Safe Extended Continuation (24h / 48h / 7d / 30d / 90d)
- Frozen strategy `v4.1` (`SCALPER_ONLY` / `S1_M5_DISP_ACTIVE`) was NOT modified or tuned during testing.
- To gracefully stop without losing state/reports/journals: `.\STOP_BOT.bat`
- To safely resume and extend this exact session (enforcing strict 8-field + provider identity & `AMBIGUOUS_GAP` checks): `.\RESUME_FORWARD_TEST.bat --hours 24` (or `--hours 48`, `--days 7`, `--days 30`, `--days 90`).
