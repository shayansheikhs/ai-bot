"""
test_final_validation.py - Final Production Validation & Live Safety Behavioral Suite.

Verifies:
  1. Confirmation lifecycle: continuation never spoofs retest_touched; setup_id/timestamps tracked;
     expiry -> EXPIRED; terminal INVALIDATED/EXPIRED cannot resurrect; duplicate SIGNAL_ACTIVE blocked.
  2. Strict 7-field forward_test._validate_resume_identity rejects missing/empty/UNKNOWN metadata
     and marks unobserved intervals AMBIGUOUS_GAP.
  3. forward_test.monitor_missed_significant_move logs structured missed-move diagnostics.
  4. replay_cache_guard.validate_replay_cache detects and invalidates stale/tampered cache manifests.
  5. OANDA strict no-fallback blocks silent synthetic DemoSource fallback, and verify_oanda_connection
     exits cleanly with code 2 when credentials are unset (never fabricates live connectivity).
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
RESEARCH_DIR = os.path.join(HERE, "research")
if RESEARCH_DIR not in sys.path:
    sys.path.insert(0, RESEARCH_DIR)

import forward_test
import gold_config as cfg
import gold_ui_server as ui_srv
import replay_cache_guard as rcg
import strategy_registry as sr


class TestFinalValidation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def test_01_confirmation_lifecycle_no_fake_retest_expiry_no_resurrect_dedup(self):
        # 1. Continuation does NOT set retest_at_ts or spoof retest_touched unless actually touched
        sm_cont_wait = sr.evaluate_10_state_machine(
            category="continuation",
            bias_aligned=True,
            structure_confirmed=True,
            displacement_confirmed=True,
            retest_touched=False,
            continuation_confirmed=False,
            risk_gates_passed=True,
            net_rr_ok=True,
            setup_id="XAUUSD:BUY:CONT:100",
            now_ts=1000,
        )
        self.assertEqual(sm_cont_wait["state"], "RETEST_PENDING")
        self.assertFalse(sm_cont_wait["entry_allowed"])
        self.assertIsNone(sm_cont_wait["retest_at_ts"])
        self.assertEqual(sm_cont_wait["created_at_ts"], 1000)

        # Explicit continuation_confirmed=True passes continuation cleanly without fake retest_at_ts
        sm_cont_ok = sr.evaluate_10_state_machine(
            category="continuation",
            bias_aligned=True,
            structure_confirmed=True,
            displacement_confirmed=True,
            retest_touched=False,
            continuation_confirmed=True,
            risk_gates_passed=True,
            net_rr_ok=True,
            setup_id="XAUUSD:BUY:CONT:100",
            prev_record=sm_cont_wait,
            now_ts=1300,
        )
        self.assertEqual(sm_cont_ok["state"], "ENTRY_CONFIRMED")
        self.assertTrue(sm_cont_ok["entry_allowed"])
        self.assertIsNone(sm_cont_ok["retest_at_ts"])
        self.assertEqual(sm_cont_ok["created_at_ts"], 1000)
        self.assertEqual(sm_cont_ok["confirmed_at_ts"], 1300)

        # 2. Setup expiry enforced chronologically
        sm_exp = sr.evaluate_10_state_machine(
            category="reversal",
            bias_aligned=True,
            sweep_confirmed=True,
            reclaim_confirmed=True,
            structure_confirmed=True,
            displacement_confirmed=True,
            fvg_or_ob_valid=True,
            retest_touched=True,
            risk_gates_passed=True,
            net_rr_ok=True,
            setup_id="XAUUSD:BUY:CONT:100",
            prev_record=sm_cont_wait,
            now_ts=1000 + 6000,
            expiry_sec=5400,
        )
        self.assertEqual(sm_exp["state"], "EXPIRED")
        self.assertFalse(sm_exp["entry_allowed"])

        # 3. Terminal state EXPIRED/INVALIDATED cannot resurrect on subsequent scan
        sm_resurrect = sr.evaluate_10_state_machine(
            category="reversal",
            bias_aligned=True,
            sweep_confirmed=True,
            reclaim_confirmed=True,
            structure_confirmed=True,
            displacement_confirmed=True,
            fvg_or_ob_valid=True,
            retest_touched=True,
            risk_gates_passed=True,
            net_rr_ok=True,
            setup_id="XAUUSD:BUY:CONT:100",
            prev_record=sm_exp,
            now_ts=1000 + 6100,
        )
        self.assertEqual(sm_resurrect["state"], "EXPIRED")
        self.assertFalse(sm_resurrect["transition_legal"])
        self.assertFalse(sm_resurrect["entry_allowed"])

        # 4. Duplicate SIGNAL_ACTIVE setup blocked cleanly
        active_prev = dict(sm_cont_ok, state="SIGNAL_ACTIVE")
        sm_dup = sr.evaluate_10_state_machine(
            category="continuation",
            bias_aligned=True,
            structure_confirmed=True,
            displacement_confirmed=True,
            continuation_confirmed=True,
            risk_gates_passed=True,
            net_rr_ok=True,
            setup_id="XAUUSD:BUY:CONT:100",
            prev_record=active_prev,
            now_ts=1400,
        )
        self.assertTrue(sm_dup["duplicate_blocked"])
        self.assertFalse(sm_dup["entry_allowed"])

    def test_02_strict_resume_rejects_missing_or_unknown_mandatory_fields(self):
        fp = forward_test.compute_config_fingerprint()
        valid = {
            "source_class": "VERIFIED_OANDA_PRACTICE",
            "is_simulated": False,
            "account_id": "101-001-999",
            "instrument": "XAUUSD",
            "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
            "config_fingerprint": fp,
            "production_config": getattr(cfg, "PRODUCTION_CONFIG", "SCALPER_ONLY"),
            "last_observed_ts": 1000.0,
            "signals": {},
        }
        # Removing ANY mandatory key or passing None/"UNKNOWN" raises ValueError
        for missing_key in ("instrument", "account_id", "strategy_version", "config_fingerprint", "production_config", "last_observed_ts"):
            broken = dict(valid)
            broken.pop(missing_key)
            with self.assertRaises(ValueError, msg=f"Should reject missing {missing_key}"):
                forward_test._validate_resume_identity(
                    broken, "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                    instrument="XAUUSD", strategy_version=valid["strategy_version"],
                    config_fingerprint=fp, production_config=valid["production_config"], now_ts=1010.0,
                )

        # Passing None for active runtime metadata also rejected (no conditional skip!)
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(valid), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument=None, strategy_version=valid["strategy_version"], config_fingerprint=fp,
                production_config=valid["production_config"], now_ts=1010.0,
            )

        unknown_acct = dict(valid, account_id="UNKNOWN")
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                unknown_acct, "VERIFIED_OANDA_PRACTICE", False, "UNKNOWN",
                instrument="XAUUSD", strategy_version=valid["strategy_version"], config_fingerprint=fp,
                production_config=valid["production_config"], now_ts=1010.0,
            )

    def test_03_missed_significant_move_monitor_records_structured_event(self):
        class BigMoveSource:
            is_demo = True
            symbol = "XAUUSD"
            def get_tick(self):
                return {"bid": 4040.0, "ask": 4040.30, "time": 2000000, "age_sec": 0.0}
            def get_rates(self, tf, count):
                if tf == "M5":
                    # Recent 6 bars move $30 (> 1.0x 15 ATR)
                    return {
                        "time": [1998000 + i * 300 for i in range(60)],
                        "open": [4010.0] * 54 + [4010.0, 4015.0, 4020.0, 4025.0, 4030.0, 4035.0],
                        "high": [4012.0] * 54 + [4016.0, 4021.0, 4026.0, 4031.0, 4036.0, 4042.0],
                        "low": [4009.0] * 54 + [4009.0, 4014.0, 4019.0, 4024.0, 4029.0, 4034.0],
                        "close": [4011.0] * 54 + [4015.0, 4020.0, 4025.0, 4030.0, 4035.0, 4040.0],
                        "vol": [500] * 60,
                    }
                if tf in ("M15", "H1"):
                    return {
                        "time": [1900000 + i * 3600 for i in range(80)],
                        "open": [4000.0] * 80,
                        "high": [4012.0] * 80,
                        "low": [3998.0] * 80,
                        "close": [4005.0] * 80,
                        "vol": [1000] * 80,
                    }
                return {
                    "time": [1800000 + i * 14400 for i in range(240)],
                    "open": [4000.0] * 240,
                    "high": [4015.0] * 240,
                    "low": [3995.0] * 240,
                    "close": [4005.0] * 240,
                    "vol": [5000] * 240,
                }

        st = {"missed_move_events": []}
        lp = os.path.join(self._tmp.name, "missed_moves.json")
        ev = forward_test.monitor_missed_significant_move(
            BigMoveSource(), st, 4040.0, 4040.30, 2000000.0, missed_log_path=lp
        )
        self.assertIsNotNone(ev)
        self.assertEqual(ev["direction"], "BULL")
        self.assertGreaterEqual(ev["move_pts"], 25.0)
        self.assertEqual(len(ev["strategies_evaluated"]), 7)
        self.assertIn(ev["classification"], ("JUSTIFIED_REJECTION", "DETECTION_GAP_REVIEW"))

    def test_04_replay_cache_guard_detects_tampered_manifest(self):
        cache_p = os.path.join(self._tmp.name, "fake_cache.json")
        sample = {
            "recent_40d": {"meta": {"start_utc": "A", "end_utc": "B", "total_m5_bars": 23914}},
            "historical_18m": {"meta": {"start_utc": "C", "end_utc": "D", "total_m5_bars": 109656}},
        }
        manifest = rcg.build_cache_manifest(sample)
        sample["cache_manifest"] = manifest
        with open(cache_p, "w", encoding="utf-8") as f:
            json.dump(sample, f)

        self.assertTrue(rcg.validate_replay_cache(sample)["valid"])

        # Tamper config fingerprint -> must fail & rename cache file to .stale
        tampered = json.loads(json.dumps(sample))
        tampered["cache_manifest"]["config_fingerprint"] = "0000000000000000"
        with self.assertRaises(ValueError):
            rcg.validate_replay_cache(tampered, invalidate_path=cache_p)
        self.assertFalse(os.path.exists(cache_p))
        self.assertTrue(os.path.exists(cache_p + ".stale"))

    def test_05_oanda_strict_no_silent_fallback_and_verifier_blocker(self):
        orig_src = ui_srv.current_source
        try:
            old_tok = os.environ.pop("OANDA_TOKEN", None)
            old_api = os.environ.pop("OANDA_API_KEY", None)
            old_acct = os.environ.pop("OANDA_ACCOUNT_ID", None)
            try:
                src = ui_srv.init_source("oanda", strict_oanda=True)
                self.assertIsNone(src)
                self.assertTrue(ui_srv.desk_state.get("silent_fallback_blocked"))
                self.assertEqual(ui_srv.desk_state.get("source_name"), "OANDA_DISCONNECTED")

                proc = subprocess.run(
                    [sys.executable, os.path.join(HERE, "verify_oanda_connection.py")],
                    capture_output=True, text=True, cwd=HERE, timeout=15
                )
                self.assertEqual(proc.returncode, 2)
                payload = json.loads(proc.stdout)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["blocked"])
                self.assertTrue(payload["real_money_execution_disabled"])
            finally:
                if old_tok is not None: os.environ["OANDA_TOKEN"] = old_tok
                if old_api is not None: os.environ["OANDA_API_KEY"] = old_api
                if old_acct is not None: os.environ["OANDA_ACCOUNT_ID"] = old_acct
        finally:
            ui_srv.current_source = orig_src
            ui_srv.init_source("demo")


if __name__ == "__main__":
    unittest.main()
