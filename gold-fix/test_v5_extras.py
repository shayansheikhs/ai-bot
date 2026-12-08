import smc_extras as ex
import smc_chart as sc
from datetime import datetime, timezone
from mt5_client import DemoSource


def _bars(px, t0=0, step=900):
    c = {k: [] for k in ("time", "open", "high", "low", "close", "vol")}
    for i, p in enumerate(px):
        c["time"].append(t0 + i * step); c["open"].append(p); c["high"].append(p + 0.5)
        c["low"].append(p - 0.5); c["close"].append(p); c["vol"].append(10.0)
    return c


def test_falling_resistance_trendline_and_break():
    px = [20, 22, 24, 22, 20, 21, 23, 21, 19, 20, 22, 20, 18, 19, 20, 21, 22, 26, 27, 28]
    c = _bars(px)
    tl = ex.trend_lines(c, sc.find_swings(c, k=1), 900)
    res = [t for t in tl if t["kind"] == "resistance"]
    assert res and res[0]["p2"] < res[0]["p1"] and res[0]["broken"]


def test_ote_levels_order():
    px = [10, 9, 8, 7, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 15, 14, 13, 12, 11]
    c = _bars(px)
    sw = sc.find_swings(c)
    ev = [{"side": "BUY", "kind": "BOS", "from_i": 4, "to_i": 9, "price": 8}]
    o = ex.ote_zone(c, ev, sw)
    assert o and o["ote_79"] < o["ote_705"] < o["ote_62"] < o["eq_50"] < o["leg_end"]


def test_ny_dst_offset():
    assert ex._ny_offset_hours(datetime(2026, 7, 1, tzinfo=timezone.utc)) == -4
    assert ex._ny_offset_hours(datetime(2026, 11, 4, tzinfo=timezone.utc)) == -5


def test_confluence_counts_only_real_factors():
    p = {"side": "BUY", "zone": None, "sweep_extreme": None, "mss_confirmed": False}
    cf = ex.confluence(p, {}, None, None, False)
    assert cf["score"] == 0 and cf["total"] == 8


def test_build_chart_has_v5_keys():
    r = sc.build_chart(DemoSource(seed=5), "15m")
    if r["ok"]:
        for k in ("trendlines", "breakers", "ote", "inducement", "killzones", "opens", "voids", "poc", "htf"):
            assert k in r
