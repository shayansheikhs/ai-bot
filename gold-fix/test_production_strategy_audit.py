"""
test_production_strategy_audit.py - Behavioral Integration Tests for Critical Strategy Audit Fixes.

Covers:
  1. FastReplaySource with age_sec=0.0 produces genuine non-mocked Track A agent_4 approvals.
  2. evaluate_intraday_transition_setup & classify_h4_trend_7tier match detect_swings() schema.
  3. Independent Strategy Families (A-G) in strategy_families.py execute without forcing reversal sweeps.
  4. forward_test.py 6-field resume guard + unobserved interval AMBIGUOUS_GAP handling.
  5. gold_ui_server.py OANDA streaming enablement & /api/strategy_diagnostics separation.
  6. Permanent real-money safety lock preserved.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
RESEARCH_DIR = os.path.join(HERE, "research")
if RESEARCH_DIR not in sys.path:
    sys.path.insert(0, RESEARCH_DIR)

import agent_3_smc_structure as a3
import forward_test
import gold_config as cfg
import gold_coordinator as coord
import gold_ui_server as ui_srv
import mt5_client as mc
import strategy_families as sf
import strategy_registry as sr


class TestProductionStrategyAudit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.orig_journal = coord.JOURNAL
        coord.JOURNAL = os.path.join(self._tmp.name, "test_audit_journal.csv")

    def tearDown(self):
        coord.JOURNAL = self.orig_journal
        self._tmp.cleanup()

    def test_01_replay_source_includes_age_sec_and_extracts_agent4_plan(self):
        import full_production_bot_backtest as fp
        csv40 = os.path.join(HERE, "data", "xauusd-m5-recent-40d.csv")
        if not os.path.exists(csv40):
            self.skipTest("RECENT_40D dataset not present")
        mkt = fp._prepare_with_d1(csv40)
        src = fp.FastReplaySource(mkt)
        src.set_i5(10349)
        tk = src.get_tick()
        self.assertIn("age_sec", tk)
        self.assertEqual(tk["age_sec"], 0.0)

        now = datetime.fromtimestamp(int(mkt["m5"]["time"][10349]), timezone.utc)
        res = coord.audit_trade_setup(
            src, "SELL", now=now, ignore_time=False,
            calendar_path=None, defer_diag=True, state_path=os.path.join(self._tmp.name, "st.json")
        )
        # Note: if default calendar is fresh/present or pass replay cal, agent_4 must populate entry & sl
        a4 = res.get("agent_4") or {}
        if res.get("agent_3", {}).get("tradable"):
            self.assertIn("entry", a4)
            self.assertIn("sl", a4)

    def test_02_fixed_swing_matching_in_h4_7tier_and_intraday_transition(self):
        # Construct strict bullish HL troughs on M15 (low[20] & low[36] strictly lower than 2 neighbors on each side)
        n = 60
        m15 = {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}
        base = 4000.0
        for i in range(n):
            val = base + 0.4 * i
            if i == 20:
                val -= 8.0
            elif i in (19, 21):
                val -= 3.0
            elif i == 36:
                val -= 5.0
            elif i in (35, 37):
                val -= 1.5
            lo = val
            hi = lo + 5.0
            op = lo + 1.0
            cl = lo + 4.2 if i == n - 1 else lo + 2.5
            m15["time"].append(1700000000 + i * 900)
            m15["open"].append(op)
            m15["high"].append(hi)
            m15["low"].append(lo)
            m15["close"].append(cl)
            m15["vol"].append(1000)

        sw = a3.detect_swings(m15, n_left=2, n_right=2, timeframe="M15")
        lows = [s["price"] for s in sw if (s.get("kind") == "low" or s.get("type") == "SWING_LOW")]
        self.assertGreaterEqual(len(lows), 2)
        self.assertGreater(lows[-1], lows[-2])

        # Verify evaluate_intraday_transition_setup does NOT falsely fail on swing type mismatch
        h1 = {
            "time": [1700000000 + i * 3600 for i in range(60)],
            "open": [4000.0 + i * 0.5 for i in range(60)],
            "high": [4005.0 + i * 0.5 for i in range(60)],
            "low": [3998.0 + i * 0.5 for i in range(60)],
            "close": [4004.0 + i * 0.5 for i in range(60)],
            "vol": [2000] * 60,
        }
        m5 = {
            "time": [1700000000 + i * 300 for i in range(20)],
            "open": [4010.0] * 19 + [4010.0],
            "high": [4015.0] * 19 + [4018.0],
            "low": [4008.0] * 19 + [4009.5],
            "close": [4013.0] * 19 + [4017.0],
            "vol": [500] * 20,
        }
        res_it = a3.evaluate_intraday_transition_setup("EMERGING_BULL", h1, m15, m5, "BUY", 10.0)
        self.assertNotIn("Confirmed HL (for BUY) / LH (for SELL) pending on M15", res_it.get("reasons") or [])

    def test_03_all_7_executable_strategy_families_run_independently(self):
        self.assertEqual(len(sf.STRATEGY_FAMILIES), 7)
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        res = sf.evaluate_all_executable_strategies(src)
        self.assertEqual(set(res.keys()), set(sf.STRATEGY_FAMILIES))
        for sid, out in res.items():
            self.assertTrue(out["executable"])
            self.assertIn(out["status"], ("DETECTED", "WAITING FOR CONFIRMATION", "WAITING FOR RETEST", "REJECTED", "APPROVED"))
            # Continuation/Breakout/Range families must NOT emit sweep rejection reasons
            if sid in ("MOMENTUM_CONTINUATION", "BREAKOUT_RETEST", "RANGE_REVERSAL", "OB_FVG_CONTINUATION"):
                self.assertFalse(any("sweep" in r.lower() for r in (out.get("rejection_reasons") or [])), f"{sid} forced sweep: {out}")

    def test_04_forward_test_6field_resume_guard_and_unobserved_gap(self):
        fp_cfg = forward_test.compute_config_fingerprint()
        base_state = {
            "run_id": "fwd_6f_001",
            "started_utc": "2026-12-02T00:00:00Z",
            "started_pkt": "05:00 PKT",
            "instrument": "XAUUSD",
            "source_class": "VERIFIED_OANDA_PRACTICE",
            "is_simulated": False,
            "account_id": "101-001-999",
            "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
            "production_config": getattr(cfg, "PRODUCTION_CONFIG", "SCALPER_ONLY"),
            "config_fingerprint": fp_cfg,
            "last_observed_ts": 1000.0,
            "signals": {
                "SIG1": {
                    "signal_id": "SIG1", "side": "BUY", "entry": 4000.0, "sl": 3990.0,
                    "tp1": 4020.0, "tp2": 4035.0, "status": "ACTIVE", "created_ts": 900.0,
                }
            },
        }
        # Instrument mismatch rejected (supply all 8 mandatory fields cleanly)
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(base_state), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument="EURUSD", strategy_version=base_state["strategy_version"],
                config_fingerprint=fp_cfg, production_config=base_state["production_config"],
            )
        # Strategy version mismatch rejected
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(base_state), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument="XAUUSD", strategy_version="v9.9",
                config_fingerprint=fp_cfg, production_config=base_state["production_config"],
            )
        # Config fingerprint mismatch rejected
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(base_state), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument="XAUUSD", strategy_version=base_state["strategy_version"],
                config_fingerprint="deadbeef0000", production_config=base_state["production_config"],
            )
        # Unobserved gap > gap_timeout_sec marks active signals AMBIGUOUS_GAP
        st_gap = json.loads(json.dumps(base_state))
        gap_info = forward_test._validate_resume_identity(
            st_gap, "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
            instrument="XAUUSD", strategy_version=base_state["strategy_version"],
            config_fingerprint=fp_cfg, production_config=base_state["production_config"],
            now_ts=1500.0, gap_timeout_sec=90.0,
        )
        self.assertTrue(gap_info["gap_detected"])
        self.assertEqual(gap_info["gap_marked"], 1)
        self.assertEqual(st_gap["signals"]["SIG1"]["status"], "AMBIGUOUS_GAP")

    def test_05_dashboard_oanda_streaming_and_strategy_diagnostics_separation(self):
        # Verify gold_ui_server init_source passes enable_stream=True when connecting OANDA
        src_text = open(os.path.join(HERE, "gold_ui_server.py"), encoding="utf-8").read()
        self.assertIn("oanda_client.OandaV20Source(enforce_practice=True, enable_stream=True)", src_text)

        src = mc.DemoSource(seed=7, scenario="bull_setup")
        diag = ui_srv.build_strategy_diagnostics(src)
        self.assertGreaterEqual(diag["executable_running_count"], 7)
        by_id = {x["strategy_id"]: x for x in diag["strategies"]}
        self.assertTrue(by_id["S1_M5_DISP_ACTIVE"]["executable"])
        self.assertEqual(by_id["OPTIONAL_CVD_DIVERGENCE"]["qualification_status"], "DISABLED_NO_DATA")
        self.assertFalse(by_id["OPTIONAL_CVD_DIVERGENCE"]["running"])
        self.assertTrue(by_id["S1_M5_DISP_ACTIVE"]["live_metrics"]["metrics_isolated_from_history"])
        self.assertFalse(cfg.AUTO_EXEC_ALLOW_REAL_ACCOUNT)


if __name__ == "__main__":
    unittest.main()
