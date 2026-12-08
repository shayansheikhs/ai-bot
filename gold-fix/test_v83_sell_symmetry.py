"""v8.3 'why no SELL' audit: BUY/SELL logic mirror-symmetric hai + MAJOR_SWEEP_STRICT flag."""
import mt5_client as mc
import agent_3_smc_structure as a3
import gold_config as cfg

C = 9000.0


def _mirror(d):
    if not d:
        return d
    out = dict(d)
    out["open"] = [C - x for x in d["open"]]
    out["close"] = [C - x for x in d["close"]]
    out["high"] = [C - x for x in d["low"]]
    out["low"] = [C - x for x in d["high"]]
    return out


class Mirror(mc.DemoSource):
    def get_rates(self, tf, n, symbol=None):
        r = super().get_rates(tf, n, symbol)
        return r if symbol and "XAG" in str(symbol).upper() else _mirror(r)


def test_find_sweep_and_mss_mirror_symmetric():
    src = mc.DemoSource(scenario="bull_setup")
    m = src.get_rates("M15", 300)
    mm = _mirror(m)
    b, s = a3.find_sweep(m, "BUY"), a3.find_sweep(mm, "SELL")
    assert b and s and b[0] == s[0] and abs((C - b[1]) - s[1]) < 1e-6 and abs((C - b[2]) - s[2]) < 1e-6
    mb, ms = a3.find_mss(m, "BUY", b[0]), a3.find_mss(mm, "SELL", s[0])
    assert mb[0] == ms[0] and mb[2] == ms[2] and abs((C - mb[1]) - ms[1]) < 1e-6


def test_agent3_sell_on_mirrored_market_equals_buy():
    b = a3.run_agent_3(mc.DemoSource(scenario="bull_setup"), "BUY", session_name="LONDON")
    s = a3.run_agent_3(Mirror(scenario="bull_setup"), "SELL", session_name="LONDON")
    for k in ("sweep_reclaimed", "mss_confirmed", "zone_ok", "rvol_pass"):
        assert b[k] == s[k], k
    assert abs(b["range_pos_1h_pct"] + s["range_pos_1h_pct"] - 100.0) < 0.2   # premium/discount inverted sahi
    assert {"BULL": "BEAR", "BEAR": "BULL", "NEUTRAL": "NEUTRAL"}[b["trend_4h"]] == s["trend_4h"]


def test_major_sweep_strict_requires_real_cross(monkeypatch):
    src = mc.DemoSource(scenario="bull_setup")
    monkeypatch.setattr(cfg, "MAJOR_SWEEP_STRICT", False)
    loose = a3.run_agent_3(src, "BUY", session_name="LONDON")
    monkeypatch.setattr(cfg, "MAJOR_SWEEP_STRICT", True)
    strict = a3.run_agent_3(src, "BUY", session_name="LONDON")
    # demo sweep extreme Asian Low se $15 neeche aur reclaim close bhi neeche -> asli sweep nahi
    assert loose["major_liquidity"] and not strict["major_liquidity"]


def test_v84_approved_config_values():
    # v8.5 research ne RVOL/counter-bias/major/zone badle (SIGNAL_RESEARCH_URDU.md)
    assert cfg.RVOL_MIN == 1.2 and cfg.MSS_MAX_AGE_BARS == 8 and cfg.COUNTER_BIAS_MIN_CONFLUENCES == 0
    assert cfg.MAJOR_SWEEP_STRICT is True and cfg.REQUIRE_MAJOR_LIQUIDITY is False
    assert cfg.ALLOWED_SESSIONS is None or "LONDON" in cfg.ALLOWED_SESSIONS
    assert cfg.MAX_RISK_USD >= 25.0 and 150 * cfg.MAX_RISK_PCT_OF_BALANCE / 100 >= 21.27
