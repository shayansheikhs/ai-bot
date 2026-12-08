# Gold MT5 Desk – Audit Fixes (CHANGES)

Behaviour baqi wahi hai. Neeche har fix ki file aur tabdeeli likhi hai.

## CRITICAL
1. **MT5 candle time UTC mein** – `mt5_client.py`: naya `broker_time_to_utc()`. `_to_dict()` aur `MT5Source.get_rates()` ab broker offset minus karte hain, isliye Asian range, PDH/PDL aur session ab asli UTC par nikalte hain (pehle 2-3 ghante ka farq tha).
2. **Manual order server par validate** – `gold_ui_server.py`: naya `validate_manual_order()`. `/api/execute_trade` ab server par fresh audit chalata hai (session, news, daily loss, open positions, risk). SL/TP/lot UI ke purane card ke bajaye fresh audit se aate hain. Side sirf BUY/SELL, `MAX_MANUAL_LOT` cap (config), aur SL/TP galat taraf hon to order reject.
3. **Daily loss limit bypass band** – `gold_coordinator.py`: executed trades ab `OPEN` status aur asli `risk_usd` ke saath log hote hain, aur outcome checker unhe bhi track karta hai. Executed trade apne signal row ki jagah count hota hai (double count khatam). Signal count mein sirf signals gine jate hain. `mt5_client.py`: naya `get_today_realized_pnl()` jo broker deal history (MAGIC_NUMBER) se aaj ka asli P/L aur lagataar losses deta hai; `broker_limit_check()` isse block karta hai.
4. **Limits ab fail closed** – `gold_coordinator.py`: journal na padha jaye (Excel lock) to `JournalReadError`, trade block hota hai, aur `already_logged` True deta hai. Broker history ya open positions ka error bhi block karta hai. `/api/reset_limits`: open trade ho to reset nahi hota, aur aaj ke rows kabhi delete nahi hote (sirf purane din archive + backup).

## HIGH
5. **Fake Order Block khatam** – `agent_3_smc_structure.py` `find_order_block()`: asli opposite candle na mile to `ob_found=False` (pehle sweep candle ko OB maan leta tha aur zone check dheela ho jata tha). Duplicate OB call bhi hataya.
6. **Grade inflation** – `agent_3`: A+ ab = major liquidity sweep + kam az kam `A_PLUS_MIN_CONFLUENCES` (default 2) extra confluences + (RVOL ya killzone). Result mein `a_plus_confluences` count bhi milta hai.
7. **Mazboot CHoCH/MSS + RVOL** – `agent_3`: naya `_last_pivot()`. MSS level ab sweep se pehle ka asli swing (fractal) hai, aur na mile to purana 3-candle level. RVOL ab sirf sweep aur MSS candle ka hai (pehle har candle ka max liya jata tha). MSS distance ka message ab config ki value dikhata hai.
8. **Trade manager** – `gold_ui_server.py` naya `manage_positions()`:
   - har position apni side (BUY/SELL) ke hisab se manage hoti hai (pehle `last_audit_buy` use hota tha);
   - broker ka `volume_step` / `volume_min` use hota hai;
   - original risk, partial-done aur adapted-TP `trade_manager_state.json` mein save hote hain, isliye restart ke baad dobara partial nahi hota;
   - jis position ka SL pehle se profit mein ho aur record na ho, uska R ka andaza nahi lagaya jata.
9. **Demo/Live journal alag** – `mt5_client.py`: `DemoSource` aur `LiveWebSource` par `is_demo=True`. `gold_coordinator.journal_for()` ab ek hi jagah journal chunta hai (server, scanner, reset, history). Purane `signals_log.csv` ke `XAUUSD-DEMO` rows `signals_demo.csv` mein shift kar diye.
10. **Backtest saaf** – `audit_trade_setup(update_outcomes=False)` default: replay ab asli journal ko M5 replay data se update nahi karta. Judas monkeypatch hataya (agent khud bar time use karta hai). Purana `replay_output/` zip se nikal diya, kyunki logic badalne ke baad woh purana hai. Backtest dobara chalayein (`python replay_backtest.py --days 30`).

## MEDIUM / LOW
- **4H candles clock par** – `mt5_client.py` `resample_by_clock()`: web mode mein 4H ab 00/04/08.. UTC buckets par banti hain (pehle count se).
- **Judas bar time** – `agent_3`: `check_judas_swing(now=bar time)`, computer clock nahi.
- **Duplicate config** – `gold_config.py`: dusra `BROKER_UTC_OFFSET_HOURS` hataya. Naye settings: `AUTO_EXEC_ALLOW_REAL_ACCOUNT`, `MAX_MANUAL_LOT`, `MANAGER_STATE_FILE`, `OUTCOME_LOOKBACK_M5`, `A_PLUS_MIN_CONFLUENCES`.
- **Outcome checker** – `gold_coordinator.py` `update_journal_outcomes()` / `_resolve_outcome()`:
  - thread lock lagaya;
  - lookback 300 se 2000 M5 candles (~7 din);
  - `WIN_TP1` ab final nahi, TP2 ya BE tak track hota hai;
  - +1R par BE rule follow hota hai (naye status: `BREAKEVEN`, `WIN_TP1_BE`);
  - errors ab print hote hain;
  - har scan mein ek dafa chalta hai (pehle 3 dafa).
- **Auto-Trader** – `gold_ui_server.py` `auto_exec_allowed()`: REAL MT5 account par Auto-Trader block hai jab tak config mein `AUTO_EXEC_ALLOW_REAL_ACCOUNT=True` na ho. Demo account `get_account()["is_demo_account"]` se pehchana jata hai. Deviation `SLIPPAGE_MAX_POINTS` se configurable hai.
- **API** – error responses mein bhi same CORS headers (`_json()` helper). `/api/scan_now` par origin check.
- **Launcher** – `launch_desktop_app.vbs`: 1.5 sec ki jagah `/api/status` ready hone tak wait (max 45 sec). Fail ho to message, aur errors `server_error.log` mein.
- **calendar.json bug** – `agent_1_session_news.py`: auto-update ab asli aaj ki date likhta hai. Pehle test/replay ka `now` likh deta tha, jis se file "purani" ho kar news gate band ho jata tha. Test ab temp calendar use karta hai.
- **Lint** – unused imports/variables aur khali f-strings saaf. pyflakes clean.
- **Clutter** – `__pycache__`, `desk_status.json`, backups aur purana `replay_output` zip mein nahi.

## Tests
- Naya `test_fixes.py` (18 tests): UTC conversion, 4H clock, manual order validation (fresh audit, lot cap, galat side, daily loss), fail-closed (journal lock, broker history error, broker daily loss), double count, partial close side/volume_step/adapted target, restart state, fake OB, BE outcome, demo journal, real-account auto-exec block.
- Purane 14 tests bhi pass. Kul: **32 passed**, pyflakes clean.

## Jo abhi nahi kiya
- App band ho to TP1 par 50% close nahi hota. Broker par sirf TP2 hota hai (MT5 mein ek position ke 2 TP nahi). Hal: 2 alag positions kholna. Yeh behaviour change hai, isliye nahi kiya.
- Paper mode abhi bhi futures (GC=F) data ko spot par shift karta hai, aur paper positions khud SL/TP hit nahi karti.
- MT5 par asli test nahi hua (yahan Windows/MT5 nahi). Pehle DEMO account par chalayein.

---

# v2 – SL hits ka hal (Nov 5, 2026)

## Asli journal ka nateeja (signals_log.csv, GC=F history se check kiya)
- Live rows sirf 3 hain (baqi 3 DEMO synthetic hain). Itne kam trades se pakka statistic nahi banta.
- **Oct 30, 05:03 PKT SELL** (journal: LOSS_SL): GC=F data mein SL kabhi hit nahi hua (MAE $13.8, SL $19.06). TP1 12:45 aur TP2 18:30 PKT par aaya. Purane outcome checker ne MT5 broker-time candles ko UTC samjha, isliye signal se 2-3 ghante PEHLE ka high (~4027) SL maan liya gaya. **Yeh fake loss tha** (v1 UTC fix isi ko theek karta hai).
- **Nov 3, 22:25 PKT SELL** (WIN_MANUAL): SL sirf $6.65 (0.37x ATR) tha. GC=F par 40 min mein SL level aa gaya, aur phir price $140 upar gayi. Ghalat direction + tight SL.
- **Nov 4, 21:37 PKT SELL** (LOSS_SL): entry/SL round numbers (4046/4066) hain. Futures-spot basis ~$22 aa raha hai (baqi dino ~$10), isliye data se pakka nahi kaha ja sakta.
- Purane trades ka risk $19-20 tha (balance $150 ka ~13%). Config $10 cap se zyada.

## Backtest mein SL ki wajah (Oct 16 / Oct 19)
- Sniper limit entry ke liye bana tha, lekin desk market par entry leta tha, is se SL $2.25-4.05 (0.16-0.29x ATR) reh jata tha.
- $150 account par 1H swing SL ($15-20) 0.01 lot par bhi risk limit se bahar hai. Isliye desk majboori mein sirf tight sniper SL par trade karta tha. **Yeh SL hits ki bunyadi wajah hai.** Hal: balance barhayein ya cent account use karein.

## v2 fixes
- `agent_4_quant_risk.py`: Sniper ab apni OB entry par **LIMIT order** (`order_type=LIMIT`, `limit_expiry_min`). Price entry se aage (SL ki taraf) ho to market, lekin SL distance phir bhi check hoti hai. SL `SNIPER_MIN_SL_ATR` (0.35) x 1H ATR se kam ho to sniper reject (`sniper_note`) aur 1H swing plan check hota hai. Option `SNIPER_SL_BEYOND_SWEEP` (default False) SL ko 15m sweep extreme ke bahar rakhta hai.
- `agent_3_smc_structure.py`: D1 bias ke khilaf trade ke liye `COUNTER_BIAS_MIN_CONFLUENCES` (3) confluences laazmi (`bias_block`). Oct 16 jaisa BULL day par weak SELL ab block hota hai.
- `gold_config.py`: `MSS_MAX_AGE_BARS` 8 se 5. Naye settings: `SNIPER_MIN_SL_ATR`, `SNIPER_LIMIT_ORDERS`, `SNIPER_LIMIT_EXPIRY_MIN`, `SNIPER_SL_BEYOND_SWEEP`, `COUNTER_BIAS_MIN_CONFLUENCES`.
- Premium/discount loosening: dono SL trades isse pass nahi hue the (Oct 19 sweep-extreme position se pass hua, jo SMC ke hisab se sahi hai). Isliye ise nahi badla.
- `mt5_client.py`: MT5 `place_limit_order()` (pending BUY/SELL LIMIT, expiry broker time mein) aur `get_pending_orders()`. Naya `PaperBookMixin` (Demo + Live Web paper): pending limit fill/expiry, aur open positions ka **SL/TP hit simulation** M5 candles + tick par (ek hi candle mein dono hon to SL pehle). Closed trades `paper_closed_trades()` mein.
- `gold_ui_server.py`: `execute_plan()` (manual + auto dono): LIMIT plan par pending order, warna market. Journal mein `PENDING` status. UI state mein `pending_orders`.
- `gold_coordinator.py`: pending orders bhi "open position" gine jate hain (stacking block). Outcome checker `PENDING` rows ko fill hone par track karta hai, warna `EXPIRED`.
- `replay_backtest.py`: limit fill simulation (expiry tak entry touch na ho to trade nahi). Profiles `v1_before`, `v2_sweep_sl`. Blocker report mein "#H" ki jagah "4H"/"15m" sahi dikhta hai.

## Before / After (same 30 din GC=F replay, $150 balance)
| Version | Trades | Win | Total R | $ | Max DD |
|---|---|---|---|---|---|
| v1 (pehle) | 3 | 33% | -1.27R | -$7.55 | 2.21R |
| v2 (ab) | 1 | 100% | +0.96R | +$6.70 | 0 |
| v2 + SL beyond sweep | 0 | - | - | - | - |

Oct 16 aur Oct 19 ke dono losers ab block hote hain. Oct 27 ka winner bhi gaya (sniper SL $3.70 < floor, aur swing $150 par risk se bahar). Naya trade: Oct 29, 01:15 PKT BUY LIMIT, +0.96R. Trades bohat kam hain, natija pakka nahi. Demo pe chala kar dekhein.

## Tests
`test_v2.py` (10 naye tests). Kul **42 passed**, pyflakes clean.

---

# v3 – Order-Flow Proxies (Nov 5, 2026)

**Note:** yeh sab APPROX hai. Free data mein asli order book/footprint nahi hota. MT5 par tick_volume (trades nahi, price changes ki ginti) aur paper mode mein Yahoo futures volume use hota hai.

## Kya add hua
- **Naya `orderflow.py`**:
  - `volume_profile()`: session (aaj UTC din) ka POC, VAH/VAL (70%), HVN/LVN. Har candle ka volume uske high-low par barabar baanta jata hai.
  - `bar_delta()` + `cvd()`: bar proxy delta = volume x (close ki range mein position), paper/backtest ke liye.
  - `tick_delta_mt5()`: live MT5 par `copy_ticks` se uptick = buy, downtick = sell (15m buckets).
  - `analyze()` + `filter_failures()`: 3 optional filters.
- **Filters** (`gold_config.py`, sab default **OFF**):
  - `OF_REQUIRE_SWEEP_RVOL` (+ `OF_SWEEP_RVOL_MIN` 1.5): sweep candle par volume spike.
  - `OF_REQUIRE_DELTA_DIV`: sweep par delta divergence/absorption (SELL: naya high lekin delta negative ya CVD kam).
  - `OF_REQUIRE_VOLUME_ZONE` (+ `OF_ZONE_TOL_ATR` 0.25): entry POC/HVN ke paas, ya FVG ek LVN par.
  - Bin size: `OF_PROFILE_BIN_USD`.
- `agent_3_smc_structure.py`: har audit mein `orderflow` data aur `of_fails`. Filter ON ho aur fail ho to signal WAIT ho jata hai (`gold_coordinator.py` mein reason dikhta hai).
- **Dashboard** (`web/index.html`, `web/app.js`, `web/style.css`): naya "Order Flow APPROX" card. Usmein POC/VAH/VAL/HVN/LVN, session volume profile chart (value area gold rang mein, POC line, live price blue line) aur CVD mini-chart (green/red), aur delta method ka label.
- `replay_backtest.py`: profiles `of_sweep_rvol`, `of_delta_div`, `of_volume_zone`.

## Backtest (30 din GC=F replay, Oct 8 – Nov 4)
| Profile | Trades | Win | Total R | Max DD |
|---|---|---|---|---|
| v2 (filters OFF) | 1 | 100% | +0.96R | 0 |
| v2 + sweep RVOL | 1 | 100% | +0.96R | 0 |
| v2 + delta div | 1 | 100% | +0.96R | 0 |
| v2 + volume zone | 1 | 100% | +0.96R | 0 |

Bara sample dekhne ke liye "wide" test chalaya: major liquidity zaroori nahi, $1000 balance, 1% risk (sirf filter test ke liye):
| Profile | Trades | Win | Total R | Max DD |
|---|---|---|---|---|
| wide (OFF) | 3 | 33% | +0.83R | 0.13R |
| wide + sweep RVOL | 1 | 100% | +0.96R | 0 |
| wide + delta div | 2 | 50% | +0.89R | 0.07R |
| wide + volume zone | 2 | 50% | +0.90R | 0.06R |

**Nateeja:** filters ne sirf breakeven (≈0R) trades hataye. Koi SL loss nahi bacha, aur sample (1-3 trades) bohat chhota hai. Is liye koi saboot nahi ke filters madad karte hain, aur **sab default OFF rakhe gaye**. Demo par data jama karke dobara dekhein.

## Tests
`test_orderflow.py` (5 naye tests): profile POC/VA, delta/CVD, filters default off / ON par block, pipeline abhi bhi signal deta hai. Kul **47 passed**, pyflakes clean.

## v4: Dashboard mein "SMC Chart" tab

- **Naya tab "SMC Chart"**: purana TradingView embed waisa hi hai. Chart ke upar "TradingView | SMC Chart" ke 2 buttons hain.
- **Lightweight Charts v4.2.3** library `web/` mein local rakhi hai, is liye internet ke baghair bhi chalti hai. License Apache-2.0 hai (`web/LWC_LICENSE.txt`) aur chart ke neeche TradingView ka attribution link diya hai.
- **Naya endpoint `/api/smc_chart?tf=1m|5m|15m|1H|4H|D`** (`smc_chart.py`). Candles desk ke apne source se aati hain (MT5 live ya paper web). Data na mile to error deta hai (fail closed), fake candles kabhi nahi.
- **Chart par kya dikhta hai:**
  - Swings (SH/SL)
  - BOS/CHoCH lines aur labels
  - Unmitigated FVG boxes
  - Order Block boxes. Mitigated OB grey dikhta hai. OB desk ka apna `find_order_block` use karta hai.
  - Asian H/L, Prev Asian H/L, PDH/PDL, PWH/PWL, EQH/EQL (desk ke agent_3 functions se)
  - Sweep arrows
  - Premium/Discount 50% line aur shading
  - BUY/SELL plan: zone, Entry, SL, TP1, TP2. Yeh last scan ke agent_3/agent_4 result se aata hai.
- **Upar-left panel** mein plan ka text dikhta hai, maslan: "SELL: price X-Y (FVG) zone me aaye to entry | Entry | SL | TP1 | TP2 | Status". Risk block ho to uski wajah bhi dikhti hai.
- **Controls:** TF switcher, har element ka on/off toggle, aur scan interval ke hisab se auto-refresh. Time PKT mein dikhta hai.
- **Note:** Chart ka BOS/CHoCH/FVG/OB chosen TF par fractal (k=2) logic se banta hai. Plan hamesha desk ke M15 scan se aata hai. Pehla scan hone se pehle plan khali rehta hai.
- **Tests:** naya `test_v4_smc_chart.py` add hua.

## v5: SMC Chart mein trend lines aur naye SMC tools

Sab objects server par (`smc_extras.py`) simple aur saaf logic se bante hain. Har ek ka apna on/off toggle hai.

- **Trend lines**: aakhri 2 swing highs girte hon to resistance, aakhri 2 swing lows uthte hon to support. Line aage extend hoti hai. Close line ke paar ho to dashed line aur "TL break" marker. **Channel** (default off) parallel line hai jo dono swings ke beech ke extreme se guzarti hai.
- **Breaker / Mitigation blocks**: jis OB ke paar candle close ho gayi woh fail OB hai. Agar fail hone wali move ne OB leg ka extreme bhi le liya to woh **Breaker** hai, warna **Mitigation** block. Dono ab ulti side ka zone hain.
- **Inducement (IDM)**: price aur sab se qareeb unmitigated POI (FVG/OB) ke beech ka aakhri minor swing (k=1). Line ke saath "taken" bhi dikhta hai agar woh le liya gaya ho.
- **OTE**: aakhri BOS/CHoCH ke impulse leg ka 0.62-0.79 box, 0.705 line aur EQ 0.5 line.
- **Killzones**: Asian/London/NY ki shading (desk config ke UTC times; PKT: 05:00-11:00, 12:00-15:30, 17:30-21:00). Sirf 1H ya us se chhote TF par.
- **Opens**: Daily Open (aaj 00:00 UTC ka pehla 15m bar), NY Midnight Open (US DST rule ke saath) aur Weekly Open (desk ka `get_weekly_levels`).
- **HTF FVG/OB overlay** (default off): 1m/5m/15m chart par 1H aur 4H ke unmitigated FVG/OB.
- **Liquidity voids** (default off): lagatar 2+ candles ke same-side FVGs ko jod kar banta hai (tez one-sided move).
- **Session H/L** (default off): pichle 3 mukammal sessions ka high/low. **Session sweeps**: in levels ka baad mein sweep hua ho to marker; "+R" ka matlab close wapas andar aa gaya (reclaim).
- **POC / VAH / VAL**: `orderflow.volume_profile` se, aaj ke 15m bars par (tick-volume proxy).
- **Confluence score**: plan par "Conf X/8" dikhta hai. Factors: sweep, CHoCH, zone, 4H trend, premium/discount, zone OTE ke andar, POC qareeb, killzone. Sirf asal data wale factors gine jate hain. Details panel mein har factor par ✓ ya ✗ hai.
- **Panel ab chart ke upar nahi aata**: chart ke upar ek alag compact bar hai jisme har side ki 1 line hai. "Details" button se pura status, risk aur confluence khulta hai.
- **MT5 indicator v2** (`SMC_Gold_Desk_Indicator_v2.zip`): trend lines/channel, OTE, killzones aur opens add hue. Yeh compile NAHI hua, sirf haath se review hua hai.
- **Tests**: naya `test_v5_extras.py` add hua (kul 55 pass).

## v6: Professional terminal UI (sirf frontend, backend logic same)

- **Poora web UI naya bana**: TradingView/Bloomberg jaisa dark terminal look.
  - Ek design system hai: CSS variables, 8px spacing grid, `#0b0e14` background, halki borders, muted text.
  - Rang: green `#26a69a`, red `#ef5350`, gold sirf kam jagah par.
- **Fonts offline**: Inter aur JetBrains Mono `web/fonts/` mein bundled hain (SIL OFL license files saath hain). Numbers tabular-numerals mein dikhte hain, is liye columns seedhe rehte hain.
- **Layout**:
  - **Header** compact hai: symbol, BID/ASK, spread, session, connection (MT5 LIVE / PAPER / DEMO), next scan timer, Scan Now, AUTO aur PKT clock.
  - **Left sidebar** mein 3 views hain:
    - Chart
    - Agents: funnel, 4 agents aur BUY/SELL checklist
    - Settings: data source, test sound, demo signal, reset limits aur guide
  - **Right panel** mein verdict, approved signal card, aur BUY/SELL **plan cards** hain. Har plan card mein entry/SL/TP1/TP2, R:R, confluence meter (X/8, hover par factors) aur status pill (APPROVED/WAITING/BLOCKED) hai.
  - **Bottom dock** ke tabs: Positions, Journal, Order Flow, Logs. Total P&L dikhta hai aur dock collapse ho sakta hai.
- **Chart toolbar**: SMC Chart / TradingView segmented switch aur TF segmented control (1m–D). 21 indicator toggles ab ek **Indicators popover** mein 4 sections mein hain (Structure, Zones, Liquidity, Time & Volume) aur switch style mein hain.
- **Chart colors saaf**: boxes zyada transparent, labels chhote, swing points par text nahi, killzone shading halki. Kam zaroori layers default off hain (aap popover se on kar sakte hain).
- **Order ticket modal**: purane browser `confirm()` ki jagah saaf modal hai. Usme side, type, lot, entry, SL, TP1, TP2, risk aur R:R dikhte hain, aur paper mode ki warning bhi. API call wahi `/api/execute_trade` hai.
- **Paper mode banner** ab neeche ek patli strip hai.
- **Responsive**: 1280 se 1920 width tak test kiya (headless Chrome screenshots).
- Sab purane element IDs aur API calls (`/api/status`, `/api/scan_now`, `/api/set_mode`, `/api/execute_trade`, `/api/close_trade`, `/api/smc_chart` waghera) wahi hain. Naya JS sirf `web/ui.js` hai. `app.js` mein sirf `confirm()` ki jagah ticket modal lagaya.

## v7 - Research filters (default OFF)
- `research/filter_study.py` + `research/filter_study_results.txt`: GC=F 1h (Jun 2024-Nov 2026) aur 15m (60 din) par simplified sweep-reversal backtest, 14 variants, walk-forward (pehli half / doosri half), $0.35 cost.
- Naye flags `gold_config.py` mein: `REQUIRE_HTF_ALIGNMENT`, `USE_ATR_REGIME_FILTER` (dono False). Logic `research_filters.py` mein, data na mile to fail-closed.
- Killzone-only, DXY confirm, rollover filter ne backtest mein nateeja behtar NAHI kiya, is liye inke flags (REQUIRE_KILLZONE, USE_USD_GATE) off hi rakhe.

## v7.1 - Dukascopy spot data par poore desk ka backtest
- `download_dukascopy.sh` / `.bat`: Dukascopy se free XAUUSD spot M5 data (Node.js `npx dukascopy-node`) `data/` folder mein.
- `replay_backtest.py --csv data/<file>.csv --balance 150 --from-date 2025-04-01`: CSV se M5/M15/H1/H4/D1 (UTC) bana kar asal desk logic chalata hai, $0.30 spread. Naye profiles: `htf_align`, `atr_regime`, `news_hist`, `htf_atr_news`.
- `research/make_hist_calendar.py`: replay ke liye purani news (FOMC asal dates + NFP pehla Friday, CPI shamil nahi).
- Bug fix: custom calendar file ko live ForexFactory feed ab overwrite nahi karta (`agent_1_session_news.py`).
- Nateeja (`research/dukascopy_results/`): Apr 2025 - Nov 2026 mein $150 par 34 trades, 20.6% WR, +3.09R, PF 1.25. Lekin Jan 2026 ke baad wali half mein PF 0.69 (9 trades). Koi filter dono halves mein behtar nahi hua, is liye sab filters default OFF hain.
- $1000 balance par ($10 risk cap) zyada trades (51) bante hain lekin PF 0.94 - bara account khud edge nahi deta, sirf zyada setups qubool hote hain.

## v7.2 - 5M sniper default OFF (sirf 1H swing plan)
- `SNIPER_ENABLE_M5 = False` (gold_config.py). Wapas chalane ke liye `True` karein.
- Dukascopy test (Apr 2025 - Nov 2026, $150): pehle 34 trades +3.09R PF 1.25 (doosri half -0.43R). Swing-only: 16 trades, 31% WR, +3.15R, PF 1.41; pehli half +2.19R, doosri half +0.96R.
- $1000 par: swing-only +1.63R PF 1.10 (pehle -1.39R PF 0.94); doosri half -0.06R (2 trades, taqreeban breakeven).
- Ahem: 2026 mein swing-only ne sirf 1-2 trade diye. Signals bohat kam aayenge, aur itne kam trades se pakka nateeja nahi nikalta. Demo par confirm karein.
- Swing + HTF alignment $150 par -0.58R tha, is liye HTF filter OFF hi hai.

## v7.3 - Zyada trades ka test (default NAHI badla)
- Naya flag `SWING_15M_PLAN` (default False): SL sirf 15m sweep extreme ke peeche. Replay profiles `m_*` (7 variants) add kiye.
- Dukascopy test ($150, Apr 2025 - Nov 2026, split 17 Jan 2026):
  - swing_only (current default): 0.8 trades/mahina, +3.15R, PF 1.41
  - minor sweeps + MSS 8: 1.3/mahina, +10.73R, PF 2.09 - lekin doosri half PF 0.83 (4 trades)
  - 15m swing plan: har combo mein nuksan (PF 0.57-0.76)
  - sab kuch on: 3.6/mahina, -13.82R, PF 0.67
- Koi variant 4+ trades/mahina aur doosri half PF >= 1.0 dono shart poori nahi karta, is liye default wohi hai.
- Zyada trades ka matlab is strategy mein zyada nuksan nikla. Doosri half mein (2026) market ne yeh setups kam diye.

## v7.4 - Signal ki asal kamzori aur sweep-continuation (research, default OFF)
- Dukascopy (May-Nov 2026) par 1256 paper trades: sweep->CHoCH reversal random direction se bhi kharab nikla (RR 1:2 par PF 0.87 vs random 0.95-0.96). Ulti direction PF 1.05-1.08.
- Matlab: trend mein sweep aksar continuation hota hai, reversal nahi.
- Naya research mode: jab reversal signal D1 aur H4 dono ke khilaf ho, trend ki taraf trade. ~3.5 trades/din, RR 1:1.5 par WR ~44%, PF 1.09 (May-Aug) / 1.13 (Aug-Nov). Edge chhota hai, is liye `ENABLE_SWEEP_CONTINUATION = False`.
- `research/continuation_report.py` se kisi bhi din ki continuation paper trades dekh sakte hain (Dukascopy CSV chahiye).
- 90% accuracy sirf bohat chhote TP / bare SL se aati hai aur expectancy kharab hoti hai; RR 1:1 par bhi WR ~52-56% hi tha.

## v7.5 - Lessons file (SL ki wajahen) + guard + auto-learning
- `lessons.json` + `LESSONS_URDU.md`: forensics ke saboot wale rules (id, condition, action, evidence, enabled).
- `lessons_guard.py`: har signal se pehle rules check; nateeja decision text mein "WARN: LESSON ..." ke taur par dikhta hai.
- `USE_LESSONS_GUARD = True`, lekin `LESSONS_GUARD_ALLOW_BLOCK = False`: desk replay mein block se nateeja kharab hua (+3.15R PF 1.41 -> -0.67R PF 0.90, 16 -> 12 trades), is liye abhi sirf warning.
- `lesson_learning.py`: signal features save, band trade `trade_features_log.csv` / `loss_log.csv` mein.
- `update_lessons.py`: 30+ trades har half aur dono halves mein farq ho to naya rule propose (khud ON nahi hota).
- `research/build_lessons.py` se lessons.json dobara ban sakti hai. Replay profiles: `guard_off`, `guard_block`.
