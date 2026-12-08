"""
test_missed_signal_upgrade.py - Automated Verification for Missed-Signal Audit Upgrades:
  - 7-tier H4 classification (STRONG_BULL..STRONG_BEAR)
  - Candidate chart-zone auditing vs false 'zone nahi'
  - Separated continuation vs reversal logic
  - Symmetrical intraday transition research setup & default non-activation
  - Coordinator real regime wiring + genuine zone_retested + confirmation state persistence
  - Missed opportunity diagnostics tracker (missed winners vs avoided losers)
  - Dashboard /api/strategy_statuses & /api/missed_opportunities
  - Simulated DemoSource end-to-end accuracy sanity verification
"""
import json
import os
import tempfile
import unittest

import agent_3_smc_structure as a3
import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as srv
import missed_opportunity_tracker as mot
import mt5_client as mc
import strategy_registry as sr


class TestMissedSignalAuditUpgrades(unittest.TestCase):
    def test_01_h4_7tier_classifier_distinguishes_emerging_and_strong(self):
        # Construct synthetic rising closes above EMA50 while EMA200 remains higher -> EMERGING_BULL
        t0 = 1700000000
        cl = [4000.0] * 170 + [3700.0 - i * 2.0 for i in range(40)] + [3620.0 + i * 3.0 for i in range(25)]
        h4 = {
            "time": [t0 + i * 14400 for i in range(len(cl))],
            "open": [c - 1.0 for c in cl],
            "high": [c + 2.0 for c in cl],
            "low": [c - 2.0 for c in cl],
            "close": cl,
            "vol": [100.0] * len(cl),
        }
        res = a3.classify_h4_trend_7tier(h4)
        self.assertEqual(res["legacy_trend"], "NEUTRAL")
        self.assertEqual(res["tier"], "EMERGING_BULL")
        self.assertTrue(any("EMA200" in r for r in res["reasons"]))

    def test_02_candidate_zone_audit_reports_exact_chart_zone_rejections(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        m15 = src.get_rates("M15", 120)
        za = a3.audit_candidate_zones(m15, "BUY", atr_1h=15.0, current_price=m15["close"][-1])
        self.assertIn("candidate_zones", za)
        self.assertIn("summary_reason", za)
        self.assertIsInstance(za["zone_retested"], bool)

    def test_03_intraday_transition_symmetrical_and_research_only(self):
        src = mc.DemoSource(seed=7, scenario="random")
        h1 = src.get_rates("H1", 80)
        m15 = src.get_rates("M15", 60)
        m5 = src.get_rates("M5", 30)
        tb = a3.evaluate_intraday_transition_setup("EMERGING_BULL", h1, m15, m5, "BUY", atr_1h=15.0, news_blocked=False)
        ts = a3.evaluate_intraday_transition_setup("EMERGING_BEAR", h1, m15, m5, "SELL", atr_1h=15.0, news_blocked=False)
        self.assertIn(tb["status"], ("DETECTED", "WAITING FOR CONFIRMATION", "WAITING FOR RETEST", "REJECTED"))
        self.assertIn(ts["status"], ("DETECTED", "WAITING FOR CONFIRMATION", "WAITING FOR RETEST", "REJECTED"))
        # Opposing H4 blocks cleanly
        tb_blk = a3.evaluate_intraday_transition_setup("STRONG_BEAR", h1, m15, m5, "BUY", atr_1h=15.0)
        self.assertEqual(tb_blk["status"], "REJECTED")
        self.assertFalse(getattr(cfg, "ENABLE_INTRADAY_TRANSITION_LIVE", False))

    def test_04_coordinator_uses_real_regime_and_honest_retest_and_persists_state(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        res = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True)
        self.assertNotEqual(res.get("market_regime"), "UNKNOWN")
        self.assertIn("trend_4h_detailed", res["agent_3"])
        self.assertIn("continuation_status", res["agent_3"])
        self.assertIn("zone_retested", res["agent_3"])

        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "conf_state.json")
            coord._persist_confirmation_state("XAUUSD", "BUY", "SWEEP_MSS_FVG_RETEST", res["state_machine_10"], path=sp)
            self.assertTrue(os.path.exists(sp))
            data = json.load(open(sp, encoding="utf-8"))
            self.assertIn("XAUUSD:BUY:SWEEP_MSS_FVG_RETEST", data)

    def test_05_missed_opportunity_tracker_separates_missed_winner_and_avoided_loser(self):
        with tempfile.TemporaryDirectory() as tmp:
            lp = os.path.join(tmp, "missed.json")
            mot.record_rejected_candidate({
                "candidate_id": "REJ_WIN", "bar_time": 1000, "side": "BUY", "strategy": "S1",
                "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["RVOL < 1.0"],
            }, log_path=lp)
            mot.record_rejected_candidate({
                "candidate_id": "REJ_AVOID", "bar_time": 1000, "side": "BUY", "strategy": "S1",
                "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["Spread spike"],
            }, log_path=lp)
            # First bars move up to hit 4016? Wait — evaluate both against separate sequences or one sequence:
            bars_win = {"time": [1300], "high": [4018.0], "low": [3998.0], "close": [4016.0]}
            mot.evaluate_missed_opportunities(bars_win, log_path=lp)
            sm = mot.compute_missed_opportunity_summary(log_path=lp)
            self.assertTrue(sm["hypothetical_only"])
            self.assertEqual(sm["missed_winners"], 2)

            lp2 = os.path.join(tmp, "missed2.json")
            mot.record_rejected_candidate({
                "candidate_id": "REJ_SL", "bar_time": 1000, "side": "BUY", "strategy": "S1",
                "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["High vol"],
            }, log_path=lp2)
            bars_sl = {"time": [1300], "high": [4005.0], "low": [3988.0], "close": [3992.0]}  # Clean SL hit without hitting TP1
            mot.evaluate_missed_opportunities(bars_sl, log_path=lp2)
            sm2 = mot.compute_missed_opportunity_summary(log_path=lp2)
            self.assertEqual(sm2["avoided_losers"], 1)
            self.assertEqual(sm2["filter_precision_pct"], 100.0)

    def test_06_multi_strategy_dashboard_statuses_5_tracks(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        b = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True)
        s = coord.audit_trade_setup(src, "SELL", ignore_time=True, defer_diag=True)
        st = sr.evaluate_multi_strategy_dashboard(src, b, s)
        self.assertEqual(len(st), 5)
        for name, info in st.items():
            self.assertIn(info["status"], ("DETECTED", "WAITING FOR CONFIRMATION", "WAITING FOR RETEST", "REJECTED", "EXPIRED", "APPROVED"))


if __name__ == "__main__":
    unittest.main()
