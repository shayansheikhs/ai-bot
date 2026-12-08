"""Unit tests for honest footprint_engine.py, MTF matrix, 5-tier decisions & session performance."""
import unittest

import footprint_engine
import heatmap_engine
import performance_tracker
from test_heatmap_engine import _FakeSource, _sample_m15


class _MultiTfFakeSource(_FakeSource):
    def get_rates(self, tf, n):
        if tf in ("M1", "M5", "M15", "H1", "H4", "D1"):
            return {k: v[-n:] for k, v in self._m15.items()}
        if tf == "M30":
            return None  # force resample fallback test
        return None


class TestFootprintAndMtf(unittest.TestCase):
    def test_footprint_never_fabricates_bid_ask_or_delta_on_otc(self):
        src = _MultiTfFakeSource(_sample_m15(80), tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 1})
        fp = footprint_engine.build_footprint(src, "15m")
        self.assertTrue(fp["ok"])
        self.assertFalse(fp["true_footprint_available"])
        self.assertIsNone(fp["bid_volume"])
        self.assertIsNone(fp["ask_volume"])
        self.assertIsNone(fp["delta"])
        self.assertIsNone(fp["cvd"])
        self.assertIsNone(fp["stacked_imbalances"])
        self.assertIn("UNAVAILABLE", fp["delta_status"])
        self.assertIn("COMEX", fp["required_feed_note"])
        self.assertIsNotNone(fp["volume_poc"])
        self.assertTrue(isinstance(fp["hvn"], list))
        self.assertTrue(isinstance(fp["lvn"], list))

    def test_mtf_matrix_covers_all_7_timeframes_and_m30_fallback(self):
        src = _MultiTfFakeSource(_sample_m15(80), tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 1})
        mtf = heatmap_engine.compute_mtf_matrix(src)
        self.assertEqual(len(mtf["timeframes"]), 7)
        self.assertIn(mtf["htf_bias"], ("BULLISH", "BEARISH", "NEUTRAL"))
        m30_row = next(r for r in mtf["timeframes"] if r["tf"] == "30m")
        self.assertTrue(m30_row["available"])

    def test_5_tier_ai_decision_strong_buy_and_wait(self):
        src = _MultiTfFakeSource(_sample_m15(80), tick={"bid": 3605.0, "ask": 3605.3, "age_sec": 1})
        hm_wait = heatmap_engine.build_heatmap(src, "15m")
        self.assertEqual(hm_wait["trade_setup"]["final_decision"], "WAIT")
        self.assertTrue(len(hm_wait["trade_setup"]["missing_confirmations"]) >= 1)

        strong_aud = {
            "buy": {
                "approved": True,
                "side": "BUY",
                "confluence_score": 88,
                "decision": "APPROVED TEST BUY",
                "agent_3": {"trend_4h": "BULL", "mss_reason": "BOS+MSS confirmed"},
                "agent_4": {"entry": 3605.0, "sl": 3595.0, "tp1": 3620.0, "tp2": 3630.0, "tp3": 3640.0, "net_rr_tp1": 1.5},
                "ict_strategy": {"primary_strategy": "SWEEP_MSS_REVERSAL", "score": 88},
            },
            "sell": {},
        }
        hm_strong = heatmap_engine.build_heatmap(src, "15m", audits=strong_aud)
        self.assertEqual(hm_strong["trade_setup"]["final_decision"], "STRONG BUY")

    def test_performance_tracker_session_stats_and_sample_honesty(self):
        rep = performance_tracker.compute_performance_report()
        self.assertIn("by_session", rep)
        self.assertIn("avg_rr", rep["overall"])
        self.assertIn("sample_reliable", rep["overall"])
        self.assertFalse(rep["overall"]["sample_reliable"])  # 13 < 30


if __name__ == "__main__":
    unittest.main()
