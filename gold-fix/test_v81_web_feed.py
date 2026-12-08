"""v8.1 paper web feed honesty/correctness tests (offline, network mocked)."""
import time
import mt5_client as mc
import smc_chart as sc


def _series(t0, n, step, base=4000.0):
    return {"time": [t0 + i * step for i in range(n)], "open": [base + i for i in range(n)],
            "high": [base + i + 2 for i in range(n)], "low": [base + i - 2 for i in range(n)],
            "close": [base + i + 1 for i in range(n)], "vol": [0.0] * n}


def _src(m15=None, m1=None, clock=None, spot=None):
    s = mc.LiveWebSource()
    data = {"15m": m15, "1m": m1}
    def fy(sym, iv, rg):
        d = data.get(iv)
        if d is not None:
            s._meta[f"{sym}:{iv}:{rg}"] = {"rmt": clock, "rmp": None}
        return d
    s._fetch_yahoo = fy
    s._get_tv_spot_data = (lambda: {"close": spot, "open": spot, "high": spot, "low": spot, "change": 0}) if spot else (lambda: None)
    if spot:
        s._tv_time = time.time()
    return s


def test_misaligned_live_point_and_forming_bar_dropped():
    t0 = 1_800_000_000 // 900 * 900
    d = _series(t0, 40, 900)
    # Yahoo style: forming bar (t0+39*900) + misaligned live point 9 min later
    for k, v in (("time", t0 + 39 * 900 + 540), ("open", 1.0), ("high", 9999.0), ("low", 1.0), ("close", 5.0), ("vol", 0.0)):
        d[k].append(v)
    clock = t0 + 39 * 900 + 540
    out = mc.LiveWebSource.closed_aligned(d, 900, clock)
    assert out["time"][-1] == t0 + 38 * 900            # forming 39th bar NOT closed
    assert all(t % 900 == 0 for t in out["time"])
    assert 9999.0 not in out["high"]


def test_get_rates_no_fake_volume_and_stable_basis():
    t0 = 1_800_000_000 // 900 * 900
    m15 = _series(t0, 40, 900)
    m1 = _series(t0 + 30 * 900, 100, 60)
    s = _src(m15, m1, clock=t0 + 40 * 900, spot=4100.0)
    r1 = s.get_rates("M15", 50)
    assert set(r1["vol"]) == {0.0}
    s._get_tv_spot_data = lambda: {"close": 4200.0, "open": 0, "high": 0, "low": 0, "change": 0}
    r2 = s.get_rates("M15", 50)
    assert r1["close"] == r2["close"]   # basis cached -> history scan-to-scan shift nahi hoti


def test_basis_matched_uses_same_timestamp():
    t0 = 1_800_000_000
    m1 = _series(t0, 30, 60, base=4000.0)
    s = _src(None, m1, clock=t0 + 30 * 60, spot=None)
    s._spot_hist = [(t0 + i * 60 + 10, m1["close"][i] + 5.0) for i in range(10)]
    b, method = s.basis()
    assert b == 5.0 and method.startswith("matched")


def test_web_forming_bars_gap_free_and_feed_status():
    now = int(time.time())
    sec = 900
    cur = now // sec * sec
    m15 = _series(cur - 50 * sec, 50, sec)            # last closed = cur-sec? clock decides
    m1 = _series(cur - 3 * sec, 3 * 15 - 5, 60)
    s = _src(m15, m1, clock=cur - 600, spot=4010.0)
    s._basis = (0.0, "test", time.time())
    b = s.get_forming_bar("M15")
    times = [x["time"] for x in b["bars"]]
    assert times[-1] == cur and all(t2 - t1 == sec for t1, t2 in zip(times, times[1:]))
    assert b["close"] == 4010.0 and b["feed"]["futures_delay_sec"] >= 600
    r = sc.live_bar(s, "15m")
    assert r["ok"] and r["feed"]["candles"].startswith("COMEX") and r["bars"]


def test_fallback_tick_reports_real_age():
    t0 = (int(time.time()) - 3600) // 900 * 900 - 40 * 900
    s = _src(_series(t0, 40, 900), None, clock=t0 + 40 * 900, spot=None)
    tk = s.get_tick()
    assert tk["age_sec"] > 600     # pehle hamesha 0 tha


def test_label_is_honest():
    assert "futures" in mc.LiveWebSource.name and "delayed" in mc.LiveWebSource.name
    assert "100% exact" not in open(mc.__file__).read()
