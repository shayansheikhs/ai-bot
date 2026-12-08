"""Unit tests for advanced_desk_engine.py, expectancy analytics & AI explanation panel."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

import advanced_desk_engine as ade
import heatmap_engine
import performance_tracker
from mt5_client import DemoSource


class TestAdvancedDesk(unittest.TestCase):
    def test_multi_tf_atr_and_8_state_regime_on_demo(self):
        src = DemoSource(seed=7, scenario="bull_setup")
        atr_res = ade.compute_multi_tf_atr(src)
        self.assertIn("1h", atr_res["timeframes"])
        self.assertTrue(atr_res["timeframes"]["1h"]["available"])
        reg = ade.detect_market_regime(src, mtf_atr=atr_res)
        self.assertIn(
            reg["regime"],
            (
                "STRONG_BULL_TREND",
                "STRONG_BEAR_TREND",
                "WEAK_TREND",
                "RANGING",
                "CONSOLIDATION",
                "BREAKOUT",
                "HIGH_VOLATILITY",
                "LOW_VOLATILITY",
            ),
        )
        self.assertTrue(len(reg["reasons"]) >= 3)

    def test_economic_calendar_missing_and_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "none.json")
            res_miss = ade.get_economic_calendar_summary(cal_path=missing)
            self.assertFalse(res_miss["available"])
            self.assertEqual(res_miss["status"], "NEWS DATA UNAVAILABLE")

            cal_p = os.path.join(tmp, "cal.json")
            now = datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)
            with open(cal_p, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "last_verified": "2026-12-02",
                        "events": [{"time_utc": "2026-12-02T13:15:00Z", "title": "US CPI", "impact": "high"}],
                    },
                    f,
                )
            res_ok = ade.get_economic_calendar_summary(now_utc=now, cal_path=cal_p)
            self.assertTrue(res_ok["available"])
            self.assertTrue(res_ok["in_blackout"])
            self.assertEqual(res_ok["status"], "BLACKOUT ACTIVE")

    def test_data_integrity_and_safety_controls(self):
        src = DemoSource(seed=7, scenario="random")
        cal_ok = ade.get_economic_calendar_summary()
        mat = ade.build_data_integrity_matrix(src, cal_summary=cal_ok)
        classes = {item["classification"] for item in mat}
        self.assertIn("REAL", classes)
        self.assertIn("CALCULATED", classes)
        self.assertIn("ESTIMATED", classes)
        self.assertIn("UNAVAILABLE", classes)

        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "safety.json")
            s1 = ade.set_emergency_stop(True, "Test halt", state_path=sp)
            self.assertTrue(s1["emergency_stop"])
            s2 = ade.update_notifications_config({"liquidity_sweeps": False}, state_path=sp)
            self.assertFalse(s2["notifications"]["liquidity_sweeps"])
            self.assertTrue(s2["emergency_stop"])

    def test_expectancy_timeframe_regime_and_ai_explanation(self):
        rep = performance_tracker.compute_performance_report()
        self.assertIn("expectancy_r", rep["overall"])
        self.assertIn("by_timeframe", rep)
        self.assertIn("by_regime", rep)

        src = DemoSource(seed=7, scenario="bull_setup")
        hm = heatmap_engine.build_heatmap(src, "15m")
        ex = hm["trade_setup"]["ai_explanation"]
        for k in ("market_bias", "decision", "confirmed", "not_confirmed", "invalidation", "next_action"):
            self.assertIn(k, ex)


if __name__ == "__main__":
    unittest.main()
