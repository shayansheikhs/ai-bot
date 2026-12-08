"""
test_audit_remediation.py - Comprehensive Behavioral Integration & Safety Verification Suite.

Covers Independent Audit Remediation Items 1-13:
  1. Mandatory strategy selector enforcement (WAIT/Research/Disabled never approve).
  2. Fail-closed safety on strategy selector, regime, and confirmation state exceptions.
  3. Approval notification ordering (TRADE_APPROVED emitted ONLY after every final gate passes).
  4. Persistent confirmation state machine (loads prior JSON, enforces chronological state transitions, blocks RETEST_PENDING, fails closed on corrupt JSON).
  5. Two-phase missed opportunity tracking (unfilled & same-bar ambiguous never counted as missed winners).
  6. Research & production strategy code parity (`detect_s1_m5_disp_candidate`).
  7. Permanent real-money execution safety lock against YAML overrides & manual/auto execution calls.
  8. Forward-test `--resume` source-identity validation and complete Section 10 report metrics.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
RESEARCH_DIR = os.path.join(HERE, "research")
if RESEARCH_DIR not in sys.path:
    sys.path.insert(0, RESEARCH_DIR)

import advanced_desk_engine as ade
import agent_bus
import agent_scalper
import forward_test
import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as ui_srv
import hf_strategy_lab
import missed_opportunity_tracker as mot
import mt5_client as mc
import strategy_registry as sr


class TestAuditRemediation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.orig_journal = coord.JOURNAL
        coord.JOURNAL = os.path.join(self._tmp.name, "test_journal.csv")

    def tearDown(self):
        coord.JOURNAL = self.orig_journal
        self._tmp.cleanup()

    def test_01_mandatory_strategy_selector_blocks_wait_and_research(self):
        self.assertTrue(cfg.ENFORCE_STRATEGY_SELECTOR)
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        sp = os.path.join(self._tmp.name, "cstate.json")

        # Baseline passes all gates when Track A is explicitly exercised in COORDINATOR_ONLY research/test mode
        ok_res = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp, production_config="COORDINATOR_ONLY")
        self.assertTrue(ok_res["approved"])

        # If strategy selector returns WAIT -> final signal MUST be WAIT and NOT approved
        sp2 = os.path.join(self._tmp.name, "cstate_wait.json")
        wait_payload = {
            "decision": "WAIT",
            "selected_strategy": None,
            "reason": "Regime HIGH_VOLATILITY blocked",
            "blocked_candidates": [],
        }
        with mock.patch.object(sr, "select_production_strategy", return_value=wait_payload):
            r_wait = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp2, production_config="COORDINATOR_ONLY")
        self.assertFalse(r_wait["approved"])
        self.assertTrue(str(r_wait["decision"]).startswith("WAIT"))
        self.assertEqual((r_wait.get("strategy_selection") or {}).get("decision"), "WAIT")
        self.assertTrue(any("blocked" in str(f).lower() or "strategy" in str(f).lower() for f in (r_wait.get("confirm_failures") or [])))

        # Research-only strategy cannot become SELECTed in production
        r_res = sr.select_production_strategy({
            "regime": "RANGING",
            "htf_bias": "NEUTRAL",
            "candidates": ["INTRADAY_TRANSITION"],
            "spread_usd": 0.30,
        })
        self.assertEqual(r_res["decision"], "WAIT")
        self.assertIsNone(r_res.get("selected_strategy"))

    def test_02_fail_closed_when_mandatory_gate_raises(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        sp = os.path.join(self._tmp.name, "cstate_fc.json")

        with mock.patch.object(sr, "select_production_strategy", side_effect=RuntimeError("selector failure")):
            r = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp)
        self.assertFalse(r["approved"])
        self.assertTrue(any("FAIL_CLOSED" in h for h in (r.get("hard_failures") or [])))
        self.assertIn("FAIL_CLOSED", r["decision"])
        self.assertEqual((r.get("state_machine_10") or {}).get("state"), "INVALIDATED")

        with mock.patch.object(ade, "detect_market_regime", side_effect=ValueError("regime corrupt")):
            r2 = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp)
        self.assertFalse(r2["approved"])
        self.assertTrue(any("FAIL_CLOSED" in h for h in (r2.get("hard_failures") or [])))

    def test_03_approval_notification_ordering_only_after_final_gate(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        posted_topics = []
        orig_post = agent_bus.bus.post

        def spy_post(sender, recipient, topic, message, *args, **kwargs):
            posted_topics.append(topic)
            return orig_post(sender, recipient, topic, message, *args, **kwargs)

        sp_block = os.path.join(self._tmp.name, "cstate_blk.json")
        with mock.patch.object(agent_bus.bus, "post", side_effect=spy_post):
            with mock.patch.object(
                sr,
                "select_production_strategy",
                return_value={"decision": "WAIT", "selected_strategy": None, "reason": "No fit"},
            ):
                r_blk = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp_block)
        self.assertFalse(r_blk["approved"])
        self.assertNotIn("TRADE_APPROVED", posted_topics)

        # Now let all final gates pass -> TRADE_APPROVED MUST be emitted
        posted_topics.clear()
        sp_ok = os.path.join(self._tmp.name, "cstate_ok.json")
        with mock.patch.object(agent_bus.bus, "post", side_effect=spy_post):
            r_ok = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp_ok, production_config="COORDINATOR_ONLY")
        self.assertTrue(r_ok["approved"])
        self.assertIn("TRADE_APPROVED", posted_topics)

    def test_04_persistent_confirmation_state_machine_and_corrupt_fail_closed(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        sp = os.path.join(self._tmp.name, "confirmation_state.json")

        # Scan 1 in RETEST_PENDING (persisted to disk, blocked!)
        retest_sm = {
            "state": "RETEST_PENDING",
            "entry_allowed": False,
            "pending_reason": "Awaiting zone pullback",
            "transitions": [],
            "states_order": [],
        }
        with mock.patch.object(sr, "evaluate_10_state_machine", return_value=retest_sm):
            r1 = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp, production_config="COORDINATOR_ONLY")
        self.assertFalse(r1["approved"])
        self.assertTrue(str(r1["decision"]).startswith("WAIT"))
        self.assertTrue(os.path.exists(sp))

        # Scan 2 loads prior RETEST_PENDING state and transitions to SIGNAL_ACTIVE -> approved!
        r2 = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp, production_config="COORDINATOR_ONLY")
        self.assertTrue(r2["approved"])

        with open(sp, "r", encoding="utf-8") as f:
            st_data = json.load(f)
        rec = next(iter(st_data.values()))
        self.assertEqual(rec["scan_count"], 2)
        self.assertEqual(rec["previous_state"], "RETEST_PENDING")
        self.assertEqual(rec["state"], "SIGNAL_ACTIVE")
        self.assertGreaterEqual(len(rec.get("transition_history") or []), 2)

        # Corrupt confirmation_state.json fails closed
        with open(sp, "w", encoding="utf-8") as f:
            f.write("{corrupt-json")
        r_corrupt = coord.audit_trade_setup(src, "BUY", ignore_time=True, defer_diag=True, state_path=sp)
        self.assertFalse(r_corrupt["approved"])
        self.assertTrue(any("FAIL_CLOSED" in h for h in (r_corrupt.get("hard_failures") or [])))

    def test_05_two_phase_missed_opportunity_tracking(self):
        lp = os.path.join(self._tmp.name, "missed_two_phase.json")

        # 1. LIMIT expires unfilled without touching entry -> NEVER missed winner
        mot.record_rejected_candidate({
            "candidate_id": "LIM_UNFILLED", "bar_time": 1000, "side": "BUY", "strategy": "S1",
            "order_type": "LIMIT", "expiry_bars": 2,
            "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["Off-session"],
        }, log_path=lp)
        # 2. LIMIT invalidated before fill (price hits TP1 without pulling back to entry)
        mot.record_rejected_candidate({
            "candidate_id": "LIM_RAN_AWAY", "bar_time": 1000, "side": "BUY", "strategy": "S1",
            "order_type": "LIMIT", "expiry_bars": 4,
            "entry": 3995.0, "sl": 3985.0, "tp1": 4015.0, "rejection_reasons": ["News blackout"],
        }, log_path=lp)

        bars1 = {
            "time": [1300, 1600, 1900],
            "high": [4008.0, 4012.0, 4016.0],
            "low": [4002.0, 4003.0, 4004.0],  # Never dips to 4000.0 or 3995.0!
            "close": [4006.0, 4010.0, 4015.0],
        }
        mot.evaluate_missed_opportunities(bars1, log_path=lp)
        sm1 = mot.compute_missed_opportunity_summary(log_path=lp)
        self.assertEqual(sm1["missed_winners"], 0)
        self.assertEqual(sm1["expired_unfilled"], 1)
        self.assertEqual(sm1["invalidated_before_entry"], 1)

        # 3. Same-bar SL+TP after entry -> HYP_AMBIGUOUS, NEVER missed winner or avoided loser
        lp2 = os.path.join(self._tmp.name, "missed_ambig.json")
        mot.record_rejected_candidate({
            "candidate_id": "AMB_SAME_BAR", "bar_time": 1000, "side": "BUY", "strategy": "S1",
            "order_type": "LIMIT", "expiry_bars": 4,
            "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["Spread"],
        }, log_path=lp2)
        # Bar 1 fills LIMIT cleanly (4000 inside [3996, 4004]), Bar 2 collides SL & TP simultaneously
        bars2 = {
            "time": [1300, 1600],
            "high": [4004.0, 4018.0],
            "low": [3996.0, 3988.0],
            "close": [4002.0, 3995.0],
        }
        mot.evaluate_missed_opportunities(bars2, log_path=lp2)
        sm2 = mot.compute_missed_opportunity_summary(log_path=lp2)
        self.assertEqual(sm2["ambiguous"], 1)
        self.assertEqual(sm2["missed_winners"], 0)
        self.assertEqual(sm2["avoided_losers"], 0)

        # 4. Proper two-phase LIMIT fill on Bar 1 followed by clean TP1 on Bar 2 -> HYP_WIN_TP1
        lp3 = os.path.join(self._tmp.name, "missed_clean_win.json")
        mot.record_rejected_candidate({
            "candidate_id": "CLEAN_WIN", "bar_time": 1000, "side": "BUY", "strategy": "S1",
            "order_type": "LIMIT", "expiry_bars": 4,
            "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "rejection_reasons": ["RVOL"],
        }, log_path=lp3)
        bars3 = {
            "time": [1300, 1600],
            "high": [4004.0, 4017.0],
            "low": [3997.0, 3998.0],
            "close": [4002.0, 4016.0],
        }
        mot.evaluate_missed_opportunities(bars3, log_path=lp3)
        sm3 = mot.compute_missed_opportunity_summary(log_path=lp3)
        self.assertEqual(sm3["missed_winners"], 1)
        self.assertTrue(sm3["recent_items"][0]["entry_triggered"])

    def test_06_research_and_production_s1_parity(self):
        # Construct deterministic M5 window ending at i=10 with valid S1 BULL displacement
        n = 15
        opens = [4000.0] * n
        highs = [4003.0] * n
        lows = [3998.0] * n
        closes = [4001.0] * n
        # Index 10: strong bullish displacement breaking above prev 6 highs (4003.0)
        opens[10] = 4000.0
        lows[10] = 3999.5
        closes[10] = 4008.0
        highs[10] = 4009.0

        m5 = {"open": opens, "high": highs, "low": lows, "close": closes}
        prod_cand = agent_scalper.detect_s1_m5_disp_candidate(
            m5, rvol15=1.35, trend_1h="BULL", trend_4h="BULL", atr_1h=12.0, idx=10
        )
        self.assertIsNotNone(prod_cand)

        mkt = {
            "m5": m5,
            "m15_idx": [30] * n,
            "h1_idx": [60] * n,
            "h4_idx": [210] * n,
            "m15_rvol": [1.35] * 35,
            "m5_rvol": [1.20] * n,
            "h1_trend": ["BULL"] * 65,
            "h4_trend": ["BULL"] * 215,
            "h1_bias": ["BULL"] * 65,
            "h1_atr": [12.0] * 65,
        }
        res_cand = hf_strategy_lab.detect_signal_for("S1_M5_DISP_ACTIVE", mkt, 10, {})
        self.assertEqual(prod_cand, res_cand)

    def test_07_real_money_execution_permanently_disabled(self):
        orig_cfg = {k: getattr(cfg, k) for k in dir(cfg) if k.isupper()}
        malicious_yaml = os.path.join(self._tmp.name, "bad_config.yaml")
        with open(malicious_yaml, "w", encoding="utf-8") as f:
            f.write(
                "auto_exec:\n"
                "  auto_exec_allow_real_account: true\n"
                "  auto_exec_allow_live: true\n"
                "  require_manual_live_approval: false\n"
                "scoring:\n"
                "  enforce_strategy_selector: false\n"
            )
        try:
            cfg.load_yaml_overrides(malicious_yaml)
            self.assertFalse(cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT)
            self.assertTrue(cfg.ENFORCE_STRATEGY_SELECTOR)
            self.assertTrue(cfg.REQUIRE_MANUAL_LIVE_APPROVAL)
        finally:
            for k, v in orig_cfg.items():
                setattr(cfg, k, v)

        class FakeRealBroker:
            is_demo = False
            name = "REAL_BROKER"
            def get_account(self):
                return {"trade_allowed": True, "balance": 50000.0}

        ok, err, params, _ = ui_srv.validate_manual_order(FakeRealBroker(), "BUY", 0.01)
        self.assertFalse(ok)
        self.assertIn("REAL_MONEY_EXECUTION_PERMANENTLY_DISABLED", err)

    def test_08_forward_test_resume_identity_guard_and_reports(self):
        saved = {
            "run_id": "fwd_test_001",
            "started_utc": "2026-12-02T00:00:00Z",
            "started_pkt": "05:00 PKT",
            "source_class": "SIMULATED_DRY_RUN",
            "is_simulated": True,
            "account_id": "DEMO",
            "duration_min": 60,
            "total_scans": 20,
            "buy_signals": 3,
            "sell_signals": 2,
            "wait_decisions": 15,
            "signals": {
                "S1": {"signal_id": "S1", "ts_utc": "T1", "ts_pkt": "P1", "side": "BUY", "strategy": "S1_M5_DISP_ACTIVE", "session": "NY", "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "tp2": 4025.0, "status": "WIN_TP2", "entry_filled": True, "r_realized": 2.0, "mfe_r": 2.1, "mae_r": 0.2, "outcome_note": ""},
                "S2": {"signal_id": "S2", "ts_utc": "T2", "ts_pkt": "P2", "side": "SELL", "strategy": "SWEEP_MSS_FVG_RETEST", "session": "LONDON", "entry": 4010.0, "sl": 4020.0, "tp1": 3995.0, "tp2": 3985.0, "status": "LOSS_SL", "entry_filled": True, "r_realized": -1.0, "mfe_r": 0.3, "mae_r": 1.0, "outcome_note": ""},
                "S3": {"signal_id": "S3", "ts_utc": "T3", "ts_pkt": "P3", "side": "BUY", "strategy": "S1_M5_DISP_ACTIVE", "session": "NY", "entry": 4005.0, "sl": 3995.0, "tp1": 4020.0, "tp2": 4030.0, "status": "EXPIRED", "entry_filled": False, "r_realized": 0.0, "mfe_r": 0.0, "mae_r": 0.0, "outcome_note": ""},
                "S4": {"signal_id": "S4", "ts_utc": "T4", "ts_pkt": "P4", "side": "BUY", "strategy": "S1_M5_DISP_ACTIVE", "session": "ASIAN", "entry": 4002.0, "sl": 3992.0, "tp1": 4017.0, "tp2": 4027.0, "status": "AMBIGUOUS_GAP", "entry_filled": True, "r_realized": 0.0, "mfe_r": 0.0, "mae_r": 0.0, "outcome_note": "gap"},
            },
        }
        # Cannot mix simulated saved state with live OANDA practice resume
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(saved, "VERIFIED_OANDA_PRACTICE", False, "101-001-999")

        summary, jpath, cpath = forward_test.write_forward_reports(saved, out_dir=self._tmp.name)
        self.assertTrue(os.path.exists(jpath))
        self.assertTrue(os.path.exists(cpath))
        self.assertTrue(os.path.exists(jpath.replace(".json", ".md")))
        self.assertEqual(summary["total_scans"], 20)
        self.assertEqual(summary["unique_approved"], 4)
        self.assertEqual(summary["entry_fills"], 3)
        self.assertEqual(summary["tp2_outcomes"], 1)
        self.assertEqual(summary["sl_outcomes"], 1)
        self.assertEqual(summary["expired_signals"], 1)
        self.assertEqual(summary["ambiguous_outcomes"], 1)
        self.assertEqual(summary["profit_factor"], 2.0)
        self.assertEqual(summary["net_r"], 1.0)
        self.assertIn("production_config", summary)
        self.assertIn("S1_M5_DISP_ACTIVE", summary["by_strategy"])
        self.assertIn("NY", summary["by_session"])


if __name__ == "__main__":
    unittest.main()
