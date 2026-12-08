"""
Institutional SMC/ICT upgrade & regression tests (v9.0):
1. Time handling: America/New_York DST shifts, 18:00 NY boundary, Silver Bullet, Asia/Karachi formatting, weekend close.
2. Strict No-Lookahead prefix-equivalence: detect_swings, detect_structure_events, detect_fvgs_ifvgs_bpr, find_order_block.
3. SMC/ICT detectors: Displacement strict vs loose, BOS vs CHoCH vs MSS, FVG/CE/IFVG/BPR, NDOG/NWOG, Fib extensions.
4. Classic filters: Wilder ADX(14), session VWAP, asymmetric news (30m before / 60m after) + events.csv.
5. Strategy & Risk guards: ICT Strategist 0-100 scorer, -3R daily stop, post-loss cooldown, duplicate zone guard, TP3 & OANDA units.
6. Connectors & Persistence: db_store SQLite round-trip, mocked OandaV20Source, ReplaySource zero-leakage basis, PaperBookMixin disk persistence.
"""
from datetime import datetime, timezone, timedelta
import json

import pytest

import gold_config as cfg
import gold_coordinator as coord
import indicators as ind
import time_utils as tu
import agent_1_session_news as a1
import agent_3_smc_structure as a3
import agent_4_quant_risk as a4
import agent_ict_strategy as ict
import db_store
import lesson_learning
import replay_backtest as rb
from mt5_client import DemoSource
from oanda_client import OandaV20Source, OandaConfigError


def _make_bars(closes, start_ts=1760000000, step=900, spread_wick=0.4):
    n = len(closes)
    times = [start_ts + i * step for i in range(n)]
    opens = [closes[0]] + list(closes[:-1])
    highs = [round(max(o, c) + spread_wick, 2) for o, c in zip(opens, closes)]
    lows = [round(min(o, c) - spread_wick, 2) for o, c in zip(opens, closes)]
    vols = [500.0 + (i % 5) * 100.0 for i in range(n)]
    return {"time": times, "open": opens, "high": highs, "low": lows, "close": list(closes), "vol": vols}


# =====================================================================
# 1. TIME HANDLING (America/New_York DST, 18:00 NY Boundary, PKT)
# =====================================================================
def test_ny_dst_transitions_and_silver_bullet_windows():
    # Winter EST (UTC-5): Jan 15 15:15 UTC = 10:15 NY (NY AM Silver Bullet) = 20:15 PKT
    winter = datetime(2026, 1, 15, 15, 15, tzinfo=timezone.utc)
    kz_w = tu.get_ict_killzones(winter, preset="ict_ny")
    assert kz_w["ny_hhmm"] == "10:15"
    assert kz_w["pkt_hhmm"] == "20:15"
    assert kz_w["in_silver_bullet"] is True
    assert kz_w["silver_bullet"]["name"] == "SB_NY_AM"

    # Summer EDT (UTC-4): July 15 14:15 UTC = 10:15 NY (stays 10:15 NY across DST!)
    summer = datetime(2026, 7, 15, 14, 15, tzinfo=timezone.utc)
    kz_s = tu.get_ict_killzones(summer, preset="ict_ny")
    assert kz_s["ny_hhmm"] == "10:15"
    assert kz_s["pkt_hhmm"] == "19:15"
    assert kz_s["in_silver_bullet"] is True
    assert kz_s["silver_bullet"]["name"] == "SB_NY_AM"

    # Weekend market close (Fri 17:05 NY -> closed; Sun 17:05 NY -> open)
    fri_after = datetime(2026, 1, 16, 22, 5, tzinfo=timezone.utc)  # 17:05 EST
    sun_after = datetime(2026, 1, 18, 22, 5, tzinfo=timezone.utc)  # 17:05 EST
    assert tu.is_weekend_market_closed(fri_after) is True
    assert tu.is_weekend_market_closed(sun_after) is False


def test_trading_day_boundary_1800_ny_vs_0000_utc():
    # Jan 15 22:50 UTC = 17:50 EST (same NY trading day: Jan 15)
    before_roll = datetime(2026, 1, 15, 22, 50, tzinfo=timezone.utc)
    # Jan 15 23:10 UTC = 18:10 EST (rolls into Jan 16 NY trading day!)
    after_roll = datetime(2026, 1, 15, 23, 10, tzinfo=timezone.utc)
    assert tu.trading_day_key(before_roll, "18:00_ny").isoformat() == "2026-01-15"
    assert tu.trading_day_key(after_roll, "18:00_ny").isoformat() == "2026-01-16"
    assert tu.trading_day_key(after_roll, "00:00_utc").isoformat() == "2026-01-15"


# =====================================================================
# 2. NO-LOOKAHEAD PREFIX EQUIVALENCE TESTS
# =====================================================================
def test_strict_no_lookahead_prefix_equivalence():
    closes = [
        4000, 4002, 4004, 4007, 4010, 4006, 4002, 3999, 3995, 3998,
        4001, 4005, 4012, 4018, 4024, 4020, 4016, 4014, 4010, 4007,
        4005, 4003, 4006, 4011, 4019, 4028, 4035, 4031, 4027, 4024,
        4029, 4034, 4042, 4038, 4033, 4030, 4036, 4044, 4050, 4045,
        4040, 4035, 4030, 4025, 4018, 4012, 4005, 3996, 3989, 3982,
    ]
    full_bars = _make_bars(closes)
    t_cut = 30
    pref_bars = {k: list(v[:t_cut]) for k, v in full_bars.items()}

    # 1) Swings confirmed on or before t_cut - 1 must match identically
    sw_pref = a3.detect_swings(pref_bars, n_left=3, timeframe="M15")
    sw_full = [s for s in a3.detect_swings(full_bars, n_left=3, timeframe="M15") if s["confirmed_idx"] < t_cut]
    assert sw_pref == sw_full

    # 2) Structure events confirmed at or before t_cut - 1 must match identically
    ev_pref = a3.detect_structure_events(pref_bars, atr_val=5.0, n_swing=3, profile="loose")
    cut_ts = full_bars["time"][t_cut - 1]
    ev_full = [e for e in a3.detect_structure_events(full_bars, atr_val=5.0, n_swing=3, profile="loose")
               if e["confirmed_time"] <= cut_ts]
    assert ev_pref == ev_full

    # 3) FVGs confirmed at or before t_cut - 1 must have identical geometry & confirmation time
    fvg_pref = a3.detect_fvgs_ifvgs_bpr(pref_bars, atr_val=5.0, timeframe="M15", profile="loose")["fvgs"]
    fvg_full = [f for f in a3.detect_fvgs_ifvgs_bpr(full_bars, atr_val=5.0, timeframe="M15", profile="loose")["fvgs"]
                if f["confirmed_time"] <= cut_ts]
    assert [(f["id"], f["zone_low"], f["zone_high"], f["ce"]) for f in fvg_pref] == [
        (f["id"], f["zone_low"], f["zone_high"], f["ce"]) for f in fvg_full
    ]

    # 4) find_order_block with max_idx capped at mss_idx cannot see future candles
    ob_pref = a3.find_order_block(pref_bars, "BUY", sweep_idx=20, mss_idx=24, max_idx=24)
    ob_full = a3.find_order_block(full_bars, "BUY", sweep_idx=20, mss_idx=24, max_idx=24)
    assert ob_pref == ob_full


# =====================================================================
# 3. SMC / ICT DETECTORS (Displacement, BOS/CHoCH/MSS, IFVG/BPR, NDOG/NWOG)
# =====================================================================
def test_displacement_strict_vs_loose_and_fvg_ifvg_bpr():
    bars = _make_bars([4000.0] * 10, spread_wick=0.1)
    # Index 5 has body 6.8 vs atr 5.0 -> 1.36x ATR (passes loose >=1.2, fails strict >=1.5)
    bars["open"][5], bars["high"][5], bars["low"][5], bars["close"][5] = 4000.0, 4007.0, 3999.9, 4006.8
    loose_m = a3.evaluate_displacement(bars, 5, atr_val=5.0, profile="loose")
    strict_m = a3.evaluate_displacement(bars, 5, atr_val=5.0, profile="strict")
    assert loose_m["is_displacement"] is True
    assert strict_m["is_displacement"] is False
    # Global DEFINITION_PROFILE="strict" must propagate without needing per-concept overrides
    import gold_config as _cfg
    _orig_prof = _cfg.DEFINITION_PROFILE
    try:
        _cfg.DEFINITION_PROFILE = "strict"
        assert a3._resolve_profile("displacement") == "strict"
        assert a3.evaluate_displacement(bars, 5, atr_val=5.0)["is_displacement"] is False
    finally:
        _cfg.DEFINITION_PROFILE = _orig_prof

    # Construct a Bullish FVG [4001 -> 4008] that gets closed through downward (IFVG) + overlapping Bearish FVG (BPR)
    seq = {
        "time": [1760000000 + i * 900 for i in range(9)],
        "open":  [4000, 4000, 4001, 4009, 4009, 4007, 3999, 3999, 4001],
        "high":  [4001, 4001, 4010, 4010, 4010, 4008, 4002, 4001, 4002],
        "low":   [3999, 3999, 4000, 4008, 4006, 3999, 3997, 3997, 3998],
        "close": [4000, 4000.5, 4009, 4009, 4007, 3999, 3998, 3999, 4000],
        "vol":   [500] * 9,
    }
    res = a3.detect_fvgs_ifvgs_bpr(seq, atr_val=3.0, timeframe="M15", profile="loose")
    assert any(f["direction"] == "BUY" and f["status"] == "mitigated" for f in res["fvgs"])
    assert any(x["type"] == "IFVG" and x["direction"] == "SELL" for x in res["ifvgs"])
    assert len(res["bprs"]) >= 1 and res["bprs"][0]["type"] == "BPR"


def test_ndog_nwog_and_fib_extensions():
    # Fri 16:45 EST (21:45 UTC in Jan) -> Sun 18:15 EST (23:15 UTC) creates both NDOG and NWOG
    t_fri = int(datetime(2026, 1, 16, 21, 45, tzinfo=timezone.utc).timestamp())
    t_sun = int(datetime(2026, 1, 18, 23, 15, tzinfo=timezone.utc).timestamp())
    m15 = {
        "time": [t_fri - 1800, t_fri - 900, t_fri, t_sun, t_sun + 900],
        "open": [4000.0, 4000.5, 4001.0, 4012.0, 4012.5],
        "high": [4001.0, 4001.5, 4002.0, 4013.0, 4013.5],
        "low": [3999.5, 4000.0, 4000.5, 4011.5, 4012.0],
        "close": [4000.5, 4001.0, 4001.5, 4012.5, 4013.0],
        "vol": [400.0] * 5,
    }
    gaps = a3.detect_ndog_nwog(m15, boundary="18:00_ny")
    assert gaps["ndog"] is not None and gaps["ndog"]["gap"] == 10.5
    assert gaps["nwog"] is not None and gaps["nwog"]["gap"] == 10.5

    ote = a3.find_ote_levels(4000.0, 4100.0, "BUY")
    assert ote["ext_1272"] == 4127.2
    assert ote["ext_1618"] == 4161.8
    assert ote["ext_2000"] == 4200.0


# =====================================================================
# 4. INDICATORS & ASYMMETRIC NEWS FILTER
# =====================================================================
def test_adx_and_session_vwap():
    closes = [4000 + i * 2.5 for i in range(45)]
    bars = _make_bars(closes, spread_wick=0.5)
    adx_res = ind.adx(bars["high"], bars["low"], bars["close"], n=14)
    assert adx_res is not None
    assert adx_res["adx"] >= 35.0
    assert adx_res["plus_di"] > adx_res["minus_di"]

    v = ind.vwap(bars)
    assert v is not None and 4000.0 < v < 4110.0


def test_asymmetric_news_30_before_60_after_and_events_csv(tmp_path, monkeypatch):
    cal = tmp_path / "calendar.json"
    cal.write_text(json.dumps({
        "last_verified": "2026-10-14",
        "events": [{"time_utc": "2026-10-14T12:30:00Z", "title": "US CPI", "impact": "high"}],
    }), encoding="utf-8")
    monkeypatch.setattr(cfg, "NEWS_BEFORE_MIN", 30)
    monkeypatch.setattr(cfg, "NEWS_AFTER_MIN", 60)

    # 35m before -> clear; 20m before -> blocked; 45m after -> blocked; 65m after -> clear
    assert a1.check_news(datetime(2026, 10, 14, 11, 55, tzinfo=timezone.utc), str(cal))["blocked"] is False
    assert a1.check_news(datetime(2026, 10, 14, 12, 10, tzinfo=timezone.utc), str(cal))["blocked"] is True
    assert a1.check_news(datetime(2026, 10, 14, 13, 15, tzinfo=timezone.utc), str(cal))["blocked"] is True
    assert a1.check_news(datetime(2026, 10, 14, 13, 35, tzinfo=timezone.utc), str(cal))["blocked"] is False

    csv_p = tmp_path / "events.csv"
    csv_p.write_text("time_utc,currency,impact,title\n2026-10-14T18:00:00Z,USD,high,FOMC Minutes\n", encoding="utf-8")
    parsed_csv = a1._load_events_csv(str(csv_p))
    assert len(parsed_csv) == 1 and parsed_csv[0]["title"] == "FOMC Minutes"


# =====================================================================
# 5. STRATEGY SCORING, RISK GUARDS (-3R / COOLDOWN / ZONE DUP), TP3 & UNITS
# =====================================================================
def test_ict_strategist_scoring_and_risk_guards(tmp_path, monkeypatch):
    rep1 = {"passed": True, "session": {"in_killzone": True, "ict_windows": {"silver_bullet": {"name": "SB_NY_AM", "label": "NY AM SB"}}}}
    rep3 = {
        "trend_ok": True, "major_liquidity": "PDL swept", "sweep_reclaimed": True,
        "mss_confirmed": True, "disp_confirmed": True, "ob_confluence": True,
        "fvg_found": True, "adx_1h": 28.0, "vwap_15m": 4010.0, "last_close_15m": 4015.0,
        "atr_1h": 12.0, "smt_found": True, "idm_swept": True,
    }
    scored = ict.ict_strategist.evaluate("BUY", rep1, rep3, {}, {"runway_pass": True}, {"smt_found": True}, {"cvd_pass": True}, {})
    assert scored["score"] >= 90 and scored["score_pass"] is True
    assert any("SILVER_BULLET" in t for t in scored["strategy_tags"])

    # Verify -3R daily stop & post-loss cooldown & duplicate zone overlap guards
    j = tmp_path / "journal.csv"
    monkeypatch.setattr(coord, "_in_memory_keys", set())
    monkeypatch.setattr(cfg, "MAX_DAILY_LOSS_USD", 9999.0)
    monkeypatch.setattr(cfg, "MAX_CONSECUTIVE_LOSSES", 10)
    monkeypatch.setattr(cfg, "MAX_DAILY_LOSS_R", 3.0)
    now = datetime(2026, 10, 14, 14, 0, tzinfo=timezone.utc)
    for k in range(3):
        coord.log_signal({
            "ts_utc": now.strftime("%Y-%m-%d %H:%M:%S"),
            "symbol": "XAUUSD", "side": "BUY", "grade": "A",
            "entry": 4000.0 + k * 20, "sl": 3990.0 + k * 20, "tp1": 4020.0 + k * 20, "tp2": 4040.0 + k * 20,
            "lot": 0.01, "risk_usd": 10.0, "key": f"MANUAL_k{k}|1", "status": "LOSS_SL",
        }, journal_path=str(j))
    # Backwrite exact timestamp on today's date since log_signal stamps utcnow
    rows = j.read_text(encoding="utf-8").splitlines()
    today_prefix = now.strftime("%Y-%m-%d %H:%M:%S")
    patched = [rows[0]] + [today_prefix + r[19:] for r in rows[1:]]
    j.write_text("\n".join(patched) + "\n", encoding="utf-8")

    msg_r = coord._journal_limits(now=now, setup_key="BUY:fresh", journal_path=str(j))
    assert msg_r and "-3.0R" in msg_r

    # Duplicate zone overlap guard (< 0.3 * ATR) after cooldown
    j2 = tmp_path / "journal2.csv"
    old_ts = (now - timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S")
    j2.write_text(
        "ts_utc,symbol,side,grade,entry,sl,tp1,tp2,lot,risk_usd,key,status\n"
        f"{old_ts},XAUUSD,BUY,A,4010.0,4000.0,4030.0,4050.0,0.01,10.0,BUY:old,SIGNAL\n",
        encoding="utf-8",
    )
    msg_dup = coord._journal_limits(now=now, setup_key="BUY:new", journal_path=str(j2), side="BUY", entry_px=4011.0, atr_1h=15.0)
    assert msg_dup and "Duplicate Zone Guard" in msg_dup


def test_tp3_and_oanda_units_and_lesson_rmap():
    src = DemoSource(scenario="bull_setup")
    r3 = a3.run_agent_3(src, "BUY", ignore_time=True) if "ignore_time" in a3.run_agent_3.__code__.co_varnames else a3.run_agent_3(src, "BUY")
    r4 = a4.run_agent_4(src, "BUY", r3)
    assert r4["risk_pass"] is True
    assert r4["tp3"] > r4["tp2"] > r4["tp1"] > r4["entry"]
    assert r4["units"] == round(r4["lot"] * 100.0, 2)
    assert lesson_learning._r_map()["WIN_TP2"] == float(cfg.TP2_R)


# =====================================================================
# 6. DATABASE, OANDA CONNECTOR, REPLAY BASIS & PAPER PERSISTENCE
# =====================================================================
def test_db_store_roundtrip_and_oanda_mock_and_replay_safety(tmp_path):
    dbp = str(tmp_path / "desk.db")
    bars = _make_bars([4000.0, 4001.5, 4003.0])
    assert db_store.save_candles("XAU_USD", "M15", bars, db_path=dbp) == 3
    loaded = db_store.load_candles("XAU_USD", "M15", limit=10, db_path=dbp)
    assert loaded["close"] == [4000.0, 4001.5, 4003.0]

    assert db_store.record_signal({
        "key": "BUY:test1", "symbol": "XAU_USD", "side": "BUY", "grade": "GRADE A+",
        "agent_4": {"entry": 4003.0, "sl": 3995.0, "tp1": 4017.4, "tp2": 4031.0, "tp3": 4051.0, "lot": 0.02, "units": 2.0, "risk_usd": 16.0},
        "ict_strategy": {"primary_strategy": "SILVER_BULLET", "score": 88},
    }, db_path=dbp) is True
    db_store.record_signal_update("BUY:test1", "WIN_TP2", price=4031.0, r_at_event=3.5, db_path=dbp)

    # OandaConfigError when credentials missing
    with pytest.raises(OandaConfigError):
        OandaV20Source(token="", account_id="", env="practice")

    # Mocked OandaV20Source parses closed complete=true candles and dynamic precision
    class _FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._p = payload
            self.text = ""
        def raise_for_status(self): pass
        def json(self): return self._p

    class _FakeSess:
        def request(self, method, url, **kw):
            if url.endswith("/instruments"):
                return _FakeResp({"instruments": [{"pipLocation": -2, "displayPrecision": 2, "minimumTradeSize": "1", "tradeUnitsPrecision": 0, "maximumOrderUnits": "10000"}]})
            return _FakeResp({"prices": [{"bids": [{"price": "4010.00"}], "asks": [{"price": "4010.30"}], "time": "2026-10-14T12:00:00Z", "tradeable": True}]})
        def close(self): pass

    oa = OandaV20Source(token="tok", account_id="acct", env="practice", session=_FakeSess())
    assert oa.get_symbol_info()["digits"] == 2
    tk = oa.get_tick()
    assert tk["bid"] == 4010.0 and tk["ask"] == 4010.3

    parsed = OandaV20Source._parse_oanda_candles(
        [
            {"time": "2026-10-14T12:00:00Z", "complete": True, "volume": 100, "mid": {"o": "4000", "h": "4002", "l": "3999", "c": "4001"}},
            {"time": "2026-10-14T12:15:00Z", "complete": False, "volume": 10, "mid": {"o": "4001", "h": "4002", "l": "4000", "c": "4001.5"}},
        ],
        [{"time": "2026-10-14T12:00:00Z", "bid": {"c": "4000.85"}, "ask": {"c": "4001.15"}}],
    )
    assert len(parsed["time"]) == 1 and parsed["spread"][0] == pytest.approx(0.3, abs=1e-4)

    # ReplaySource basis override & PaperBookMixin disk persistence round-trip
    rs = rb.ReplaySource.__new__(rb.ReplaySource)
    assert rs.basis() == (0.0, "replay")

    pfile = str(tmp_path / "paper_pos.json")
    d1 = DemoSource(scenario="bull_setup")
    d1.enable_paper_persistence(pfile)
    res_ex = d1.execute_order("BUY", 0.02, sl=4460.0, tp=4500.0, comment="persist")
    assert res_ex["success"] is True

    d2 = DemoSource(scenario="bull_setup")
    d2.enable_paper_persistence(pfile)
    assert len(d2.get_open_positions()) == 1 and "persist" in d2.get_open_positions()[0]["comment"]


def test_runway_m15_swing_toggle_chart_tf_aliases_and_bos_pullback(monkeypatch):
    import smc_chart
    import agent_liquidity as al
    import gold_config as cfg

    # 1. Chart TF_MAP must accept lowercase 1h / 4h / 1d without 503 Unknown TF
    assert smc_chart.TF_MAP["1h"] == "H1"
    assert smc_chart.TF_MAP["4h"] == "H4"
    assert smc_chart.TF_MAP["1d"] == "D1"

    # 2. Delayed 1-bar BOS pullback continuation (BOS_PB) + strict no-lookahead
    bars = _make_bars([3900.0] * 36)
    for k in range(25, 31):
        bars["open"][k], bars["high"][k], bars["low"][k], bars["close"][k] = 3900.0, 3903.0, 3896.0, 3898.0
    # Pullback bar 31..32 (green pullback up to 3908)
    bars["open"][31], bars["high"][31], bars["low"][31], bars["close"][31] = 3898.0, 3906.0, 3897.5, 3905.0
    bars["open"][32], bars["high"][32], bars["low"][32], bars["close"][32] = 3905.0, 3908.0, 3901.0, 3902.0
    # Strong bear BOS bar 33 breaking below 6-bar low (3896)
    bars["open"][33], bars["high"][33], bars["low"][33], bars["close"][33] = 3902.0, 3902.5, 3882.0, 3884.0
    # Bar 34 pulls back into break (3894 <= 3896 + 0.35*15 = 3901.25), calm body < 0.30*ATR
    bars["open"][34], bars["high"][34], bars["low"][34], bars["close"][34] = 3884.5, 3894.0, 3884.0, 3887.0
    # Extra future bar 35 must not change bar-34 cut detection
    bars["open"][35], bars["high"][35], bars["low"][35], bars["close"][35] = 3887.0, 3888.0, 3870.0, 3871.0

    prefix_34 = {k: v[:35] for k, v in bars.items()}
    monkeypatch.setattr(cfg, "ENABLE_CONT_BOS", True)
    monkeypatch.setattr(cfg, "ENABLE_CONT_BOS_PULLBACK", True)
    res_pb = a3.find_trend_continuation(prefix_34, "SELL", 15.0)
    assert res_pb is not None and res_pb["tag"] == "BOS" and res_pb["trigger_idx"] == 33

    # 3. RUNWAY_INCLUDE_M15_SWINGS=False ignores random M15 fractal lows when checking SELL runway
    m15_sw = _make_bars([3920.0] * 40)
    # Create an isolated 5-bar external swing low at index 20 at price 3885 (close to entry 3888)
    m15_sw["low"][20] = 3885.0
    for idx in range(15, 26):
        if idx != 20:
            m15_sw["low"][idx] = 3895.0
    mapper = al.LiquidityMapper()
    mock_src = type("S", (), {"get_rates": lambda *a, **k: None})()
    monkeypatch.setattr(cfg, "RUNWAY_INCLUDE_M15_SWINGS", False)
    r_clean = mapper.audit_liquidity(mock_src, "SELL", m15_sw, None, 3888.0, 3910.0, 15.0)
    assert r_clean["nearest_target_px"] is None and r_clean["runway_pass"] is True
    monkeypatch.setattr(cfg, "RUNWAY_INCLUDE_M15_SWINGS", True)
    r_sw = mapper.audit_liquidity(mock_src, "SELL", m15_sw, None, 3888.0, 3910.0, 15.0)
    assert r_sw["nearest_target_px"] == 3885.0 and r_sw["runway_pass"] is False

    # 4. config.yaml live overrides load cleanly without mutating defaults permanently
    orig_vals = (cfg.AUTO_BREAKEVEN_R, cfg.REQUIRE_KILLZONE, cfg.VWAP_HARD_GATE)
    try:
        loaded = cfg.load_yaml_overrides()
        assert loaded.get("AUTO_BREAKEVEN_R") == 1.5
        assert cfg.REQUIRE_KILLZONE is False and cfg.VWAP_HARD_GATE is False
    finally:
        cfg.AUTO_BREAKEVEN_R, cfg.REQUIRE_KILLZONE, cfg.VWAP_HARD_GATE = orig_vals
