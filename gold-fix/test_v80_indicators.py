"""v8.0 indicator regression tests (PDH/PDL day boundary, OB candle, flat bars, OTE fib)."""
from datetime import datetime, timezone

import agent_3_smc_structure as a3
import smc_chart as sc
import smc_extras as ex
from replay_backtest import load_dukascopy_csv


def _bars(spec):
    d = {k: [] for k in ("time", "open", "high", "low", "close", "vol")}
    for iso, o, h, l, c in spec:
        d["time"].append(int(datetime.fromisoformat(iso + "+00:00").timestamp()))
        for k, v in zip(("open", "high", "low", "close", "vol"), (o, h, l, c, 1)):
            d[k].append(v)
    return d


def test_pdh_pdl_monday_uses_friday_not_sunday_stub():
    spec = [("2026-10-09 0%d:00" % h, 100, 110 + h, 90 - h, 100) for h in range(0, 10)]       # Friday: H 119, L 81
    spec += [("2026-10-09 15:00", 100, 130, 95, 100)]                                         # Friday ka high 130
    spec += [("2026-10-11 22:00", 100, 101, 99, 100), ("2026-10-11 23:00", 100, 102, 98, 100)]  # Sunday stub
    spec += [("2026-10-12 07:00", 100, 105, 97, 100)]                                         # Monday
    lv = a3.get_major_liquidity_levels(_bars(spec))
    assert (lv["pdh"], lv["pdl"]) == (130, 81)
    assert (lv["prev_asia_high"], lv["prev_asia_low"]) == (115, 85)


def test_pdh_normal_weekday():
    spec = [("2026-10-13 10:00", 1, 50, 40, 1), ("2026-10-13 20:00", 1, 55, 45, 1), ("2026-10-14 08:00", 1, 60, 30, 1)]
    lv = a3.get_major_liquidity_levels(_bars(spec))
    assert (lv["pdh"], lv["pdl"]) == (55, 40)


def _ob_case():
    # down move, bearish candle, displacement up breaks swing high at i=8, aur i=9 bhi bearish (break ke BAAD)
    o = [10, 10, 11, 12, 11, 10, 9.5, 9, 10.5, 13.4, 13]
    c = [10, 11, 12, 11, 10, 9.5, 9, 9.8, 13, 13.0, 13.2]
    h = [max(a, b) + 0.2 for a, b in zip(o, c)]
    l = [min(a, b) - 0.2 for a, b in zip(o, c)]
    t = list(range(0, 900 * len(o), 900))
    return {"time": t, "open": o, "high": h, "low": l, "close": c, "vol": [1] * len(o)}


def test_chart_ob_is_before_break_and_box_starts_at_ob_candle():
    c = _ob_case()
    e = {"kind": "BOS", "side": "BUY", "from_i": 2, "to_i": 8, "price": 12.2}
    old = a3.find_order_block(c, "BUY", 2, 8)              # agent default (unchanged): break ke baad wali candle bhi dekhta
    assert old["ob_idx"] == 9
    obs = sc.find_obs(c, [e])
    assert obs and obs[0]["from_i"] < obs[0]["break_i"] == 8
    assert obs[0]["from_i"] == 6  # aakhri bearish candle break se pehle


def test_breaker_fail_counted_after_break_only():
    c = _ob_case()
    o = {"side": "BUY", "from_i": 6, "break_i": 8, "top": 9.7, "bottom": 8.8}
    assert ex.breaker_mitigation(c, [o]) == []  # break ke baad koi close bottom se neeche nahi


def test_dukascopy_flat_bars_skipped(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("timestamp,open,high,low,close,volume\n"
                 "1760140800000,4190.4,4190.4,4190.4,4190.4,0\n"
                 "1760220000000,4193.3,4195.2,4185.9,4187.5,0.06\n")
    d = load_dukascopy_csv(str(p))
    assert d["time"] == [1760220000]


def test_chart_ote_uses_618_786():
    c = {"time": list(range(0, 900 * 6, 900)), "high": [10, 9, 8, 12, 15, 14], "low": [9, 8, 7, 9, 13, 13],
         "close": [9, 8, 7.5, 11, 14, 13.5], "open": [10, 9, 8, 9, 12, 14]}
    z = ex.ote_zone(c, [{"side": "BUY", "to_i": 3}], [{"type": "low", "i": 2, "price": 7}])
    assert z["ote_62"] == round(15 - 8 * 0.618, 2) and z["ote_79"] == round(15 - 8 * 0.786, 2)
