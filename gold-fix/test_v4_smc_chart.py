import smc_chart as sc
from mt5_client import DemoSource


def test_build_chart_demo_all_tfs():
    s = DemoSource(seed=3)
    for tf in ["1m", "5m", "15m", "1H", "4H", "D"]:
        r = sc.build_chart(s, tf)
        if not r["ok"]:
            assert "fail closed" in r["error"] or "nahi" in r["error"]
            continue
        assert r["candles"] and all(c["high"] >= c["low"] for c in r["candles"])
        for f in r["fvgs"]:
            assert f["top"] > f["bottom"]


def test_unknown_tf_and_no_source():
    assert not sc.build_chart(DemoSource(), "7m")["ok"]
    assert not sc.build_chart(None, "15m")["ok"]


def test_structure_bos_choch():
    c = {"open": [], "high": [], "low": [], "close": [], "time": list(range(40))}
    px = [10, 12, 14, 12, 10, 8, 6, 8, 10, 12, 15, 17, 15, 13, 11, 9, 7, 5, 3, 1]
    for p in px + px:
        c["open"].append(p); c["high"].append(p + 0.5); c["low"].append(p - 0.5); c["close"].append(p)
    ev = sc.find_structure(c, sc.find_swings(c))
    assert ev and {"BOS", "CHoCH"} & {e["kind"] for e in ev}
