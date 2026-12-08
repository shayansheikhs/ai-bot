# Independent audit: final accuracy and regression release
Date: 2026-12-05 PKT. Scope: independently inspect supplied ZIP, reproduce historical research, repair narrowly scoped UI defects. No real-money orders or external calls performed.

## Verified UI findings and changes
1. `web/agent_floor.css` previously declared a two-row grid for Floor and Heatmap mode ("hdr hdr", "side main"), despite the HTML containing named policy and telemetry grid areas. Those rows were omitted from this mode, causing implicit grid placement. Patched four explicit rows matching the ordinary dashboard; both banners retained.
2. `web/style.css`: header labels could overflow into the right-side controls when symbol/policy/feed labels grew. Added a shrinkable horizontally scrolling quote group, fixed control group shrink, and truncated the longest policy chip.
3. `web/heatmap_view.js`: original Promise.all of 11 API requests meant one failing or hung auxiliary request blocked drawing every candle. Chart now draws independently; requests have an 8-second timeout, failures are named, repeated same-timeframe refreshes coalesce, old-timeframe requests are aborted and ignored, and a failed refresh labels any retained chart last snapshot.
4. No change to production strategy, provider, signal filters, risk, execution or original archive data. Original ZIP entries retained byte-for-byte except three frontend files. New Node regression test and this report added.

### Tests actually executed
- Node syntax validation (app, ui, floor, heatmap, smc chart): passed.
- `node tests/test_dashboard_isolation.js`: passed (grid rows, independent paint with deliberately hanging auxiliary request, HTTP 503 optional COMEX request, duplicate refresh suppression). DOM/canvas fixtures, not full visual browser.
- Started actual Python dashboard in isolated **synthetic DEMO** with alternate port; HTTP 200 and parsed JSON for 9 routes: status (SCALPER_ONLY), agent_comms, heatmap (120 candles), footprint, system_health, smc_chart (300 candles), strategies, comex_orderflow, forward_test. No broker/live testing.
- Actual `validate_replay_cache()` on supplied cache: valid, 32 fingerprints. Checked `AUTO_EXEC_ALLOW_REAL_ACCOUNT=False` in source. No changes to guard-tracked files.
- Browser visual test blocked: playwright installed but Chromium launcher referenced absent /usr/lib/chromium/chromium. Full pytest blocked by unavailable pytest dependency; no claim of new 228-test pass. Existing 228 pass is a supplied report, not independently re-run.
- Required desktop acceptance: open Floor and Heatmap, test BUY/SELL, theme, inspector, timeframes and layers, check no overlap / blank canvas at 1366x768 and 1920x1080, confirm chart and other pages remain operational. No paid data required; actual COMEX/L2 stays unavailable without licensed feed.

## Historical reproduction
Executed supplied research code on 112,888 merged M5 historical bars and 555 archived Biquote M5 bars. Reproduced report exactly:
| Track | OOS filled | WR | PF | Net R | Signals/day |
|---|---:|---:|---:|---:|---:|
| A | 402 | 35.82% | .904 | -24.2020 | 2.18 |
| C | 159 | 54.09% | 1.287 | +18.9699 | .76 |
| D | 94 | 56.38% | 1.542 | +18.8685 | .44 |

### Critical research flaws
- run_sleeve() sets three-bar cooldown but does not reserve pending or active positions through close. Trade CSVs independently counted overlapping entry creation while previous reported trades were not closed: A 204/624, B 19/222, C 32/268, D 13/156 (IS+OOS). Max concurrent A=4; C/D=3. Production policy one-position parity is therefore not established.
- A uses single TP2 outcome; C/D use 55% partial at 1R, 2.2R target, 0.9R BE; live forward engine uses different management (50% partial at its signal TP1; see forward_test.py). Comparison confounds filters, entry, and exit policy. It also calls detector directly, rather than full production runtime gates.
- The historical research simulator models transaction costs; not bid/ask tick-level executions. Split dates constrain signal creation but exits may cross split boundaries. Previously inspected date ranges cannot be treated as a newly untouched future sample.
- Selection logic for extra sleeves consults pooled OOS when qualifying/ranking. Further tuning on that set invalidates independent final holdout. Need new prospective data.
- Actual LLM vetoed all 31 candidates in supplied AI decision log/report; historic Track D is deterministic validation, not independent AI trading alpha.

### Diagnostic sensitivity run (not a production parity backtest)
Re-ran unchanged research detectors/costs/management with an isolated reservation until exit, or original limit TTL for unfilled, plus existing cooldown. This changes overlap behavior only; no promotion.
| Track | Pooled OOS N | WR | PF | Net R | Signals/day |
|---|---:|---:|---:|---:|---:|
| A |255|38.04%|1.091|+13.6179|1.38|
| C |141|52.48%|1.185|+11.1946|.67|
| D |86|55.81%|1.498|+15.8172|.40|
OOS1 PF A .935, C .776, D .802 (all losing). D's latest holdout contains only 5 fills. Thus D is research-only, not yet qualified for real money or production promotion. The archived Biquote window gave A four fills, C and D zero. No live accuracy established.

## Release decision
Keep v4.1 frozen SCALPER_ONLY, real-money disabled. UI fixes can be tried independently of strategy research. Do not claim 65–80% accuracy, ten daily signals, or production improvement. Before promotion: compare A/C/D under identical actual execution management, enforce max one pending/active setup and all runtime gates, freeze settings before a genuinely future Biquote prospective sample, report filled/expired/rejected trades and net returns after costs. Minimum sample target 30 closed trades per track is preliminary, not proof. Do not reintroduce LLM veto or add new agents until end-to-end parity and desktop UI regression tests pass.
