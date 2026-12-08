# BIQUOTE TIMEFRAME DATA REPORT

- **Generated (UTC):** `2026-12-03T22:54:49Z`
- **Raw Array Ordering Discovery:** Biquote `/api/XAUUSD/ohlc` returns bars **DESCENDING** (newest first, with optional incomplete `isOpen: true` bar at index 0). `biquote_client.parse_ohlc_payload()` drops `isOpen: true` bars and reverses to **strictly ascending UTC timestamps**.

## 1. All 7 Timeframes Retention & Integrity Summary (`limit=1000` test)
| TF | Interval | Closed Bars | Rolling Cap | Oldest Closed (UTC) | Newest Closed (UTC) | Span (days) | Duplicates | OHLC OK | Median `tickVolume` | Gaps (Session/Rollover) |
|---|---|---:|---:|---|---|---:|---:|---|---:|---:|
| `M1` | `1m` | 300 | 300 | `2026-12-03T16:57:00Z` | `2026-12-03T21:56:00Z` | 0.21 | 0 | `True` | 139 | 0 |
| `M5` | `5m` | 288 | 288 | `2026-12-02T20:55:00Z` | `2026-12-03T21:50:00Z` | 1.04 | 0 | `True` | 847 | 1 |
| `M15` | `15m` | 192 | 192 | `2026-12-01T19:45:00Z` | `2026-12-03T21:30:00Z` | 2.07 | 0 | `True` | 2110 | 2 |
| `M30` | `30m` | 192 | 192 | `2026-11-27T15:30:00Z` | `2026-12-03T21:00:00Z` | 6.23 | 0 | `True` | 4240 | 4 |
| `H1` | `1h` | 168 | 168 | `2026-11-24T08:00:00Z` | `2026-12-03T20:00:00Z` | 9.5 | 0 | `True` | 9426 | 8 |
| `H4` | `4h` | 180 | 180 | `2026-10-23T16:00:00Z` | `2026-12-03T16:00:00Z` | 41.0 | 0 | `True` | 32226 | 6 |
| `D1` | `1d` | 499 | 500 | `2025-04-27T00:00:00Z` | `2026-12-02T00:00:00Z` | 584.0 | 0 | `True` | 198859 | 83 |

## 2. Multi-Limit Matrix (10 / 100 / 500 / 1000)
| TF | Lim 10 | Lim 100 | Lim 500 | Lim 1000 |
|---|---:|---:|---:|---:|
| `M1` | 11 | 101 | 301 | 301 |
| `M5` | 11 | 101 | 289 | 289 |
| `M15` | 11 | 101 | 193 | 193 |
| `M30` | 11 | 101 | 193 | 193 |
| `H1` | 11 | 101 | 169 | 169 |
| `H4` | 11 | 101 | 181 | 181 |
| `D1` | 11 | 101 | 500 | 500 |

## 3. Pagination & Rolling-Window Finding
- Official docs confirm `/ohlc` serves a **fixed rolling window** per interval (M1=300, M5=288, M15=192, M30=192, H1=168, H4=180, D1=500 closed bars).
- Passing older `from`/`to` dates outside that rolling window returns `HTTP 200` with `0` bars (not deep archive pagination).

## 4. Strategy Indicator Warmup Assessment (`SCALPER_ONLY` v4.1)
- **M5 S1 Displacement (`>= 8` M5 bars):** **288 closed M5 bars** (~25h) — **SUFFICIENT**.
- **M15 RVOL (`>= 21` M15 bars):** **192 closed M15 bars** (~48h) — **SUFFICIENT**.
- **H1 EMA20/EMA50 + ATR14 (`>= 50` H1 bars):** **168 closed H1 bars** (~7 days) — **SUFFICIENT**.
- **H4 EMA50/EMA200 (`>= 200` H4 bars):** Biquote rolling cap is **180 closed H4 bars** (~41 days). `agent_scalper.compute_h4_trend()` safely returns `'NEUTRAL'` when `< 200` bars and automatically uses H1 EMA20/EMA50 trend fallback without error. `BiquoteSource` persists closed Biquote bars atomically to `logs/biquote_cache/xauusd_candles.json` so H4 grows organically beyond 200 bars as sessions run, without ever fabricating candles.
- **Volume Compatibility:** `volume` is `0` on all OTC FX/Commodity bars; `tickVolume` (integer tick count, e.g. median ~360 per M5 bar) is mapped explicitly to `vol` with disclosure that it is **NOT** COMEX/exchange volume or order-flow delta.
