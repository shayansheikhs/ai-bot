"""Unit tests for honest OANDA/Web Bookmap-inspired heatmap_engine.py."""
import unittest

import heatmap_engine


class _FakeSource:
    name = "OANDA Practice (XAU_USD)"
    symbol = "XAU_USD"
    is_demo = False
    is_replay = False

    def __init__(self, m15, d1=None, tick=None):
        self._m15 = m15
        self._d1 = d1
        self._tick = tick

    def get_tick(self):
        return self._tick

    def get_rates(self, tf, n):
        if tf == "M15":
            return {k: v[-n:] for k, v in self._m15.items()}
        if tf == "D1" and self._d1:
            return {k: v[-n:] for k, v in self._d1.items()}
        return None


def _sample_m15(n=60):
    t0 = 1796000000
    bars = {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}
    px = 3600.0
    for i in range(n):
        o = px
        c = px + (0.6 if i % 2 == 0 else -0.4)
        h = max(o, c) + 0.8
        l = min(o, c) - 0.8
        bars["time"].append(t0 + i * 900)
        bars["open"].append(round(o, 2))
        bars["high"].append(round(h, 2))
        bars["low"].append(round(l, 2))
        bars["close"].append(round(c, 2))
        bars["vol"].append(500.0)
        px = c
    return bars


class TestHeatmapEngine(unittest.TestCase):
    def test_stale_tick_or_disconnected_returns_wait_for_data(self):
        res_disc = heatmap_engine.build_heatmap(None, "15m")
        self.assertFalse(res_disc["ok"])
        self.assertEqual(res_disc["trade_setup"]["final_decision"], "WAIT FOR DATA")

        bars = _sample_m15()
        stale_src = _FakeSource(bars, tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 300})
        res_stale = heatmap_engine.build_heatmap(stale_src, "15m")
        self.assertTrue(res_stale["ok"])
        self.assertFalse(res_stale["validation"]["valid"])
        self.assertEqual(res_stale["trade_setup"]["final_decision"], "WAIT FOR DATA")

    def test_profile_buckets_and_volume_honesty(self):
        bars = _sample_m15()
        d1 = {
            "time": [1795900000 + i * 86400 for i in range(8)],
            "open": [3600.0] * 8,
            "high": [3625.0] * 8,
            "low": [3580.0] * 8,
            "close": [3610.0] * 8,
            "vol": [10000.0] * 8,
        }
        src = _FakeSource(bars, d1=d1, tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 2})
        res = heatmap_engine.build_heatmap(src, "15m")
        self.assertTrue(res["ok"])
        self.assertTrue(res["validation"]["valid"])
        self.assertEqual(len(res["profile_buckets"]), 48)
        for b in res["profile_buckets"]:
            self.assertNotIn("buy_vol", b)
            self.assertNotIn("sell_vol", b)
            self.assertGreaterEqual(b["intensity"], 0.0)
            self.assertLessEqual(b["intensity"], 1.0)
        self.assertGreaterEqual(res["vah"], res["poc"])
        self.assertLessEqual(res["val"], res["poc"])
        wall_labels = {w["label"] for w in res["liquidity_walls"]}
        self.assertIn("PDH", wall_labels)
        self.assertIn("PWL", wall_labels)

    def test_contextual_sweep_and_absorption_detection(self):
        bars = _sample_m15(60)
        # Put a strong wick sweep above PDH=3620 on last bar with high tick vol & close back below 3620
        bars["open"][-1] = 3617.0
        bars["high"][-1] = 3624.5
        bars["low"][-1] = 3616.0
        bars["close"][-1] = 3617.2  # compressed body (~0.2), large upper wick (>35%), reclaim < 3620
        bars["vol"][-1] = 950.0     # RVOL = 1.9x (>= 1.4x absorption & >= 1.05x sweep)
        d1 = {
            "time": [1795900000, 1795986400],
            "open": [3605.0, 3610.0],
            "high": [3620.0, 3621.0],
            "low": [3590.0, 3595.0],
            "close": [3612.0, 3615.0],
            "vol": [10000.0, 10000.0],
        }
        src = _FakeSource(bars, d1=d1, tick={"bid": 3617.2, "ask": 3617.5, "age_sec": 1})
        res = heatmap_engine.build_heatmap(src, "15m")
        self.assertTrue(any("Buy-Side Liquidity Sweep" in s["sweep_type"] for s in res["sweeps"]))
        self.assertTrue(any("Potential" in a["label"] or "Possible" in a["label"] for a in res["absorptions"]))
        self.assertNotIn("cvd", res["volume_analysis"])

    def test_25_field_trade_setup_completeness(self):
        bars = _sample_m15()
        src = _FakeSource(bars, tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 1})
        res = heatmap_engine.build_heatmap(src, "15m")
        ts = res["trade_setup"]
        required = {
            "instrument", "data_source", "timestamp", "current_price", "market_bias",
            "market_structure", "liquidity_zone", "liquidity_type", "sweep_status",
            "absorption_status", "volume_behavior", "session_context", "entry_trigger",
            "potential_entry_zone", "stop_loss", "invalidation_level", "take_profit_1",
            "take_profit_2", "take_profit_3", "risk_to_reward", "setup_confidence",
            "supporting_evidence", "conflicting_evidence", "data_limitations", "final_decision",
        }
        self.assertTrue(required.issubset(set(ts.keys())))
        self.assertIn(ts["final_decision"], ("STRONG BUY", "BUY", "WAIT", "WAIT FOR CONFIRMATION", "SELL", "STRONG SELL", "NO TRADE", "WAIT FOR DATA"))


if __name__ == "__main__":
    unittest.main()
