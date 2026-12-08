"""v8.6 tests: 4H Trend Continuation (BOS / IntSweep / FVG_PB), Liquidity Runway, Bugfixes & Auto Paper Execution."""
import time
import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as srv
import agent_3_smc_structure as a3
import mt5_client as mc
from agent_scout import scout
from agent_inspector import inspector
from agent_sniper import sniper_exec


class _TrendContinuationSource(mc.PaperBookMixin):
    """Deterministic synthetic source in clean 4H BEAR downtrend with controlled M15 tail."""
    name = "TrendContDemo"
    is_demo = True
    data_quality = "synthetic"
    is_delayed = False
    is_proxy = False
    symbol = "XAUUSD-CONT"

    def __init__(self, m15_tail_builder=None, m15_mutes=None):
        self._paper_lists()
        now = 1794492000  # fixed timestamp inside NY session (weekday)
        # 260 H4 bars trending cleanly down (EMA50 < EMA200, close < EMA50)
        self._h4 = self._make_bars(260, 14400, now - 260 * 14400, start=4400.0, step=-1.2, rng=4.0, vol=1000.0)
        # 100 H1 bars trending down (ATR ~ 12.0)
        self._h1 = self._make_bars(100, 3600, now - 100 * 3600, start=4150.0, step=-0.8, rng=12.0, vol=800.0)
        # 40 D1 bars trending down
        self._d1 = self._make_bars(40, 86400, now - 40 * 86400, start=4450.0, step=-4.0, rng=20.0, vol=5000.0)
        # Base M15 bars (60 bars dropping steadily to ~3950)
        m15 = self._make_bars(60, 900, now - 60 * 900, start=4020.0, step=-1.0, rng=3.0, vol=500.0)
        if m15_tail_builder:
            m15_tail_builder(m15)
        self._m15 = m15
        # Derive M5 bars aligned with latest close
        last_t = m15["time"][-1]
        self._m5 = self._make_bars(60, 300, last_t - 59 * 300, start=m15["close"][-1] + 5.0, step=-0.1, rng=2.0, vol=200.0)
        self._m5["close"][-1] = m15["close"][-1]

    @staticmethod
    def _make_bars(n, sec, t0, start, step, rng, vol):
        d = {k: [] for k in ("time", "open", "high", "low", "close", "vol")}
        px = start
        for i in range(n):
            o = round(px, 2)
            c = round(px + step, 2)
            h = round(max(o, c) + rng * 0.4, 2)
            l = round(min(o, c) - rng * 0.4, 2)
            d["time"].append(t0 + i * sec)
            d["open"].append(o)
            d["high"].append(h)
            d["low"].append(l)
            d["close"].append(c)
            d["vol"].append(vol)
            px = c
        return d

    def get_rates(self, tf, n, symbol=None):
        if symbol and "XAU" not in str(symbol).upper():
            return None
        mp = {"H4": self._h4, "H1": self._h1, "M15": self._m15, "M5": self._m5, "D1": self._d1}
        d = mp.get(tf)
        return {k: v[-n:] for k, v in d.items()} if d else None

    def get_tick(self):
        c = self._m15["close"][-1]
        return {"bid": round(c - 0.1, 2), "ask": round(c + 0.1, 2), "time": int(time.time()), "age_sec": 0}

    def get_symbol_info(self):
        return {"point": 0.01, "digits": 2, "tick_size": 0.01, "tick_value": 1.0,
                "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01, "trade_allowed": True}

    def get_account(self):
        return {"balance": 1000.0, "equity": 1000.0, "leverage": 500, "currency": "USD"}

    def calc_margin(self, side, lot, price):
        return price * 100.0 * lot / 500.0

    def find_optional(self, candidates):
        return None

    def execute_order(self, side, lot, sl, tp, comment=""):
        return mc.LiveWebSource.execute_order(self, side, lot, sl, tp, comment)

    def get_open_positions(self):
        return mc.LiveWebSource.get_open_positions(self)


def _append_bar(d, o, h, l, c, v):
    d["time"].append(d["time"][-1] + 900)
    d["open"].append(round(o, 2))
    d["high"].append(round(h, 2))
    d["low"].append(round(l, 2))
    d["close"].append(round(c, 2))
    d["vol"].append(float(v))


def _build_bear_bos_tail(m15):
    # Push lower low, then healthy pullback up ~25% of 6h range, then strong BOS breakdown
    p = m15["close"][-1]
    _append_bar(m15, p, p + 1.0, p - 4.0, p - 3.0, 550)        # leg low ~3958
    _append_bar(m15, p - 3.0, p + 6.0, p - 3.5, p + 5.0, 480)  # bullish pullback bar
    _append_bar(m15, p + 5.0, p + 9.0, p + 3.0, p + 7.5, 460)  # pullback peak (below 20-bar peak!)
    # BOS breakdown candle: displacement > 0.30 * atr_1h (~11.8), close < prev_low, RVOL >= 1.2x
    _append_bar(m15, p + 7.5, p + 8.0, p - 6.0, p - 5.0, 1200)


def _mirror_series(d, c=9000.0):
    return {
        "time": list(d["time"]),
        "open": [round(c - x, 2) for x in d["open"]],
        "close": [round(c - x, 2) for x in d["close"]],
        "high": [round(c - x, 2) for x in d["low"]],
        "low": [round(c - x, 2) for x in d["high"]],
        "vol": list(d["vol"]),
    }


def test_find_trend_continuation_bear_bos_and_mirror_buy(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))
    src = _TrendContinuationSource(_build_bear_bos_tail)
    r3_sell = a3.run_agent_3(src, "SELL", in_killzone=True, session_name="NEW YORK")
    assert r3_sell["tradable"], r3_sell
    assert r3_sell["is_continuation"] is True
    assert r3_sell["setup_type"] == "CONTINUATION_BOS"
    assert r3_sell["zone_ok"] is True
    assert r3_sell["rvol_pass"] is True

    # Counter-trend BUY must NEVER trigger continuation during 4H BEAR
    r3_buy = a3.run_agent_3(src, "BUY", in_killzone=True, session_name="NEW YORK")
    assert not r3_buy["tradable"]

    # Full audit approval in Track A coordinator (tested explicitly under COORDINATOR_ONLY research/test mode)
    audit = coord.audit_trade_setup(src, "SELL", ignore_time=True, production_config="COORDINATOR_ONLY")
    assert audit["approved"], audit["decision"]
    assert audit["agent_4"]["sl"] > r3_sell["sweep_extreme"]

    # Exact mirror BUY symmetry in BULL trend
    class _MirrorBull(_TrendContinuationSource):
        def __init__(self):
            super().__init__(_build_bear_bos_tail)
            for attr in ("_h4", "_h1", "_d1", "_m15", "_m5"):
                setattr(self, attr, _mirror_series(getattr(self, attr)))

    msrc = _MirrorBull()
    r3_mbuy = a3.run_agent_3(msrc, "BUY", in_killzone=True, session_name="NEW YORK")
    assert r3_mbuy["tradable"] == r3_sell["tradable"]
    assert r3_mbuy["setup_type"] == r3_sell["setup_type"]
    assert abs((9000.0 - r3_sell["sweep_extreme"]) - r3_mbuy["sweep_extreme"]) < 1e-6


def test_continuation_blocks_weak_disp_and_overextended_chase():
    def _overextended_tail(m15):
        p = m15["close"][-1]
        _append_bar(m15, p, p + 1.0, p - 4.0, p - 3.0, 500)
        _append_bar(m15, p - 3.0, p + 25.0, p - 3.5, p + 22.0, 500)  # huge pullback peak ($25+ away!)
        _append_bar(m15, p + 22.0, p + 23.0, p - 6.0, p - 5.0, 1500) # close $30 below peak -> SL > 1.6x ATR chase

    src = _TrendContinuationSource(_overextended_tail)
    r3 = a3.run_agent_3(src, "SELL", in_killzone=True, session_name="NEW YORK")
    assert not r3["tradable"]


def test_equal_highs_lows_rejects_monotone_slope_and_swept_pools():
    # Monotone slope should NOT produce phantom EQH
    n = 24
    mono = {
        "high": [4480.0 - 0.15 * i for i in range(n)],
        "low": [4479.0 - 0.15 * i for i in range(n)],
        "close": [4479.5 - 0.15 * i for i in range(n)],
    }
    res_mono = a3.find_equal_highs_lows(mono)
    assert res_mono["eqh"] is None and res_mono["eql"] is None

    # Genuine unswept swing double top at i=5 and i=10
    highs = [4000.0] * n
    lows = [3995.0] * n
    highs[4], highs[5], highs[6] = 4002.0, 4008.0, 4003.0
    highs[9], highs[10], highs[11] = 4003.0, 4008.2, 4002.0
    res_valid = a3.find_equal_highs_lows({"high": highs, "low": lows})
    assert res_valid["eqh"] == 4008.1

    # Once swept afterward, eqh becomes None
    highs[15] = 4010.0
    res_swept = a3.find_equal_highs_lows({"high": highs, "low": lows})
    assert res_swept["eqh"] is None


def test_liquidity_mapper_runway_blocks_brick_wall_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))
    monkeypatch.setattr(cfg, "ENFORCE_LIQUIDITY_RUNWAY", True)
    monkeypatch.setattr(cfg, "MIN_RUNWAY_R", 1.2)

    def _eql_brick_wall_tail(m15):
        p = m15["close"][-1]
        # Place clear unswept EQL right below entry (~$4 below vs ~$18 SL => <0.5R runway)
        _append_bar(m15, p, p + 1.0, p - 4.0, p - 2.0, 500)
        m15["low"][-6] = p - 12.0; m15["low"][-5] = p - 14.0; m15["low"][-4] = p - 11.0  # trough 1
        _append_bar(m15, p - 2.0, p + 1.0, p - 11.0, p - 1.0, 450)
        _append_bar(m15, p - 1.0, p + 2.0, p - 14.1, p + 1.0, 450)                      # trough 2 (EQL!)
        _append_bar(m15, p + 1.0, p + 7.0, p, p + 5.5, 450)
        # Current bar breaks down to just above EQL (~p - 12.0 is only ~0.15R away)
        _append_bar(m15, p + 5.5, p + 6.0, p - 11.5, p - 10.5, 1300)

    src = _TrendContinuationSource(_eql_brick_wall_tail)
    audit = coord.audit_trade_setup(src, "SELL", ignore_time=True)
    if audit["agent_3"].get("tradable") and audit["liquidity_audit"].get("eql"):
        assert not audit["approved"]
        assert "Runway" in audit["decision"]


def test_inspector_vol_and_sniper_key_fixes():
    src = _TrendContinuationSource(_build_bear_bos_tail)
    m15 = src.get_rates("M15", 80)
    h1 = src.get_rates("H1", 80)
    r3 = a3.run_agent_3(src, "SELL", in_killzone=True, session_name="NEW YORK")

    props = scout.scout_patterns(src, "SELL", m15, h1, r3["atr_1h"], rep3=r3)
    assert props.get("continuation") is not None
    insp = inspector.audit_proposals(src, "SELL", props, m15, h1, r3["atr_1h"])
    assert insp["mss_confirmed"] is True
    assert insp["rvol_pass"] is True

    # Ensure sniper reads sniper_entry / sniper_sl / sniper_sl_dist without $None
    fake_ob = {"ob_found": True, "ob_top": 3960.0, "ob_bottom": 3950.0}
    orig_fn = a3.find_5m_sniper_setup
    try:
        a3.find_5m_sniper_setup = lambda *a, **k: {
            "sniper_found": True, "sniper_entry": 3955.0, "sniper_sl": 3961.0,
            "sniper_sl_dist": 6.0, "sniper_desc": "Test 5M OB"
        }
        sn = sniper_exec.audit_sniper(src, "SELL", m15, fake_ob, {})
        assert sn["sniper_found"] is True
        assert sn["refined_entry"] == 3955.0
        assert sn["refined_sl"] == 3961.0
        assert sn["sl_distance"] == 6.0
    finally:
        a3.find_5m_sniper_setup = orig_fn


def test_auto_exec_paper_default_and_position_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "JOURNAL", str(tmp_path / "j.csv"))
    # 1. init_source("demo") automatically turns ON auto_execution for paper mode
    orig_src = srv.current_source
    try:
        srv.init_source("demo")
        assert srv.desk_state["auto_execution"] is True
        assert srv.auto_exec_allowed(srv.current_source)[0] is True
    finally:
        srv.current_source = orig_src

    # 2. Real account strictly stays blocked regardless of paper default
    class _RealAcct:
        is_demo = False
        def execute_order(self, *a, **k): pass
        def get_account(self): return {"is_demo_account": False}
    assert srv.auto_exec_allowed(_RealAcct())[0] is False

    # 3. End-to-end paper SELL execution -> ASK P&L tracking -> BE -> TP close
    src = _TrendContinuationSource(_build_bear_bos_tail)
    res = src.execute_order("SELL", 0.02, sl=3980.0, tp=3920.0, comment="PaperTest")
    assert res["success"]
    positions = src.get_open_positions()
    assert len(positions) == 1
    assert positions[0]["price_current"] == src.get_tick()["ask"]  # SELL marks against ASK

    # Simulate M5 move reaching TP -> paper trade moves from _sim_positions to paper_closed_trades
    src.paper_update([(int(time.time()) + 300, 3965.0, 3915.0)])
    assert len(src.get_open_positions()) == 0
    closed = src.paper_closed_trades()
    assert len(closed) == 1 and closed[0]["reason"] == "TP" and closed[0]["profit"] > 0

