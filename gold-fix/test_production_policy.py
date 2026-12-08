"""
test_production_policy.py - Behavioral Verification of Centralized Production Configuration Policy.

Proves under untouched default configuration (`cfg.PRODUCTION_CONFIG == "SCALPER_ONLY"`):
  1. Centralized policy defaults (`SCALPER_ONLY` default; `COORDINATOR_ONLY` & `COMBINED` research/testing only),
     frozen strategy version, permanent real-money execution disablement, and invalid-config fail-closed.
  2. `strategy_registry.py` demotes `SWEEP_MSS_FVG_RETEST` to `RESEARCH`, keeps ONLY `S1_M5_DISP_ACTIVE`
     as `PRODUCTION`, and `select_production_strategy` selects ONLY `S1_M5_DISP_ACTIVE` in `SCALPER_ONLY`
     while never substituting a different strategy when a non-actionable strategy is requested.
  3. An otherwise approved Track A signal (`DemoSource(scenario="bull_setup")`, proven `approved=True`
     in `COORDINATOR_ONLY` mode) has `track_a_analysis_approved=True` yet `approved=False`,
     `actionable=False`, `policy_blocked=True`, NO `TRADE_APPROVED` agent_bus emission, and preserves full
     SMC/ICT analysis fields in default `SCALPER_ONLY` mode.
  4. Defense-in-depth across ALL execution/alert routes: even if Track A `coord.audit_trade_setup` is
     mocked to return `approved=True`, `forward_test`, `gold_ui_server.perform_scan`,
     `gold_ui_server.validate_manual_order`, `live_entry_scanner`, `gold_scanner.scan_once`, and
     `alerts_telegram.notify_signal` ALL block Track A in `SCALPER_ONLY` mode while accepting `S1_M5_DISP_ACTIVE`.
  5. Forward-test reports include `production_config`, and `_validate_resume_identity` rejects
     missing or mismatched `production_config`.
  6. Replay cache integrity covers `production_policy.py` and all decision/replay dependencies
     and invalidates caches on `production_config` or dependency changes.
"""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
RESEARCH_DIR = os.path.join(HERE, "research")
if RESEARCH_DIR not in sys.path:
    sys.path.insert(0, RESEARCH_DIR)

import agent_bus
import agent_scalper
import alerts_telegram as tg
import forward_test
import gold_config as cfg
import gold_coordinator as coord
import gold_scanner as gs
import gold_ui_server as ui_srv
import live_entry_scanner as les
import mt5_client as mc
import production_policy as pp
import replay_cache_guard as rcg
import strategy_registry as sr


class TestProductionPolicy(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.orig_journal = coord.JOURNAL
        coord.JOURNAL = os.path.join(self._tmp.name, "policy_journal.csv")

    def tearDown(self):
        coord.JOURNAL = self.orig_journal
        self._tmp.cleanup()

    def test_01_centralized_policy_defaults_frozen_and_fail_closed(self):
        self.assertEqual(pp.get_production_config(), "SCALPER_ONLY")
        self.assertEqual(getattr(cfg, "PRODUCTION_CONFIG", None), "SCALPER_ONLY")
        self.assertTrue(getattr(cfg, "STRATEGY_VERSION_FROZEN", False))
        self.assertFalse(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", True))

        info = pp.get_production_config_info()
        self.assertEqual(info["mode"], "SCALPER_ONLY")
        self.assertEqual(info["tier"], "PRODUCTION")
        self.assertEqual(info["actionable_strategies"], ["S1_M5_DISP_ACTIVE"])
        self.assertTrue(info["allow_scalper"])
        self.assertFalse(info["allow_coordinator"])
        self.assertFalse(info["allow_v3_fast"])
        self.assertTrue(info["real_money_execution_disabled"])

        for m in ("COORDINATOR_ONLY", "COMBINED"):
            ri = pp.get_production_config_info(m)
            self.assertEqual(ri["tier"], "RESEARCH_TESTING_ONLY")

        with self.assertRaises(ValueError):
            pp.normalize_production_config("INVALID_MODE")
        with self.assertRaises(ValueError):
            pp.normalize_production_config("")
        with self.assertRaises(ValueError):
            pp.normalize_production_config(None)

    def test_02_registry_and_selector_enforce_scalper_only_and_no_substitution(self):
        prod_specs = [
            sid for sid, spec in sr.STRATEGY_REGISTRY.items()
            if spec.get("qualification_status") == "PRODUCTION"
        ]
        self.assertEqual(prod_specs, ["S1_M5_DISP_ACTIVE"])
        self.assertEqual(sr.STRATEGY_REGISTRY["SWEEP_MSS_FVG_RETEST"]["qualification_status"], "RESEARCH")
        self.assertEqual(sr.STRATEGY_REGISTRY["INTRADAY_TRANSITION"]["qualification_status"], "RESEARCH")

        # Default SCALPER_ONLY selects ONLY S1_M5_DISP_ACTIVE
        sel = sr.select_production_strategy({
            "regime": "WEAK_TREND",
            "htf_bias": "BULL",
            "news_blocked": False,
            "data_quality_ok": True,
            "spread": 0.30,
        })
        self.assertEqual(sel["decision"], "SELECT")
        self.assertEqual(sel["selected"]["id"], "S1_M5_DISP_ACTIVE")
        self.assertEqual(sel["production_config"], "SCALPER_ONLY")

        # Requesting Track A (SWEEP_MSS_FVG_RETEST) or any RESEARCH strategy in SCALPER_ONLY returns WAIT (no fallback)
        for req_id in ("SWEEP_MSS_FVG_RETEST", "INTRADAY_TRANSITION", "MOMENTUM_CONTINUATION", "OPTIONAL_CVD_DIVERGENCE"):
            sel_wait = sr.select_production_strategy({
                "regime": "WEAK_TREND",
                "htf_bias": "BULL",
                "news_blocked": False,
                "data_quality_ok": True,
                "spread": 0.30,
                "preferred_strategy_id": req_id,
            })
            self.assertEqual(sel_wait["decision"], "WAIT", f"{req_id} must be WAIT in SCALPER_ONLY")
            self.assertIsNone(sel_wait["selected"])

        # RESEARCH & DISABLED_NO_DATA stay blocked even in COMBINED / COORDINATOR_ONLY
        for mode in ("COORDINATOR_ONLY", "COMBINED"):
            for req_id in ("INTRADAY_TRANSITION", "MOMENTUM_CONTINUATION", "OPTIONAL_CVD_DIVERGENCE"):
                sel_res = sr.select_production_strategy({
                    "regime": "WEAK_TREND",
                    "htf_bias": "BULL",
                    "news_blocked": False,
                    "data_quality_ok": True,
                    "spread": 0.30,
                    "preferred_strategy_id": req_id,
                    "production_config": mode,
                })
                self.assertEqual(sel_res["decision"], "WAIT")

    def test_03_approved_track_a_setup_non_actionable_in_scalper_only_but_preserves_analysis(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        sp_co = os.path.join(self._tmp.name, "state_coord_only.json")
        sp_sc = os.path.join(self._tmp.name, "state_scalper_only.json")

        # Disable strict major sweep temporarily on this DemoSource setup just like legacy mechanics tests
        orig_strict = cfg.MAJOR_SWEEP_STRICT
        cfg.MAJOR_SWEEP_STRICT = False
        try:
            # Verify the setup genuinely qualifies in COORDINATOR_ONLY mode
            r_co = coord.audit_trade_setup(
                src, "BUY", ignore_time=True, defer_diag=True, state_path=sp_co, production_config="COORDINATOR_ONLY"
            )
            self.assertTrue(r_co["approved"], f"Expected Track A approval in COORDINATOR_ONLY: {r_co['decision']}")

            # Now run exact same setup under default SCALPER_ONLY mode
            topics = []
            orig_post = agent_bus.bus.post

            def spy_post(sender, recipient, topic, payload, *args, **kwargs):
                topics.append(topic)
                return orig_post(sender, recipient, topic, payload, *args, **kwargs)

            with mock.patch.object(agent_bus.bus, "post", side_effect=spy_post):
                r_sc = coord.audit_trade_setup(
                    src, "BUY", ignore_time=True, defer_diag=True, state_path=sp_sc
                )

            self.assertTrue(r_sc["track_a_analysis_approved"])
            self.assertFalse(r_sc["approved"])
            self.assertFalse(r_sc["actionable"])
            self.assertTrue(r_sc["policy_blocked"])
            self.assertEqual(r_sc["production_config"], "SCALPER_ONLY")
            self.assertNotIn("TRADE_APPROVED", topics)

            # Preserved analysis modules: SMC, ICT, Liquidity, FVG/OB zones still computed cleanly
            self.assertTrue(r_sc["agent_3"]["tradable"])
            self.assertTrue(r_sc["agent_3"]["mss_confirmed"])
            self.assertIn("trend_4h_detailed", r_sc["agent_3"])
            self.assertIn("liquidity_audit", r_sc)
            self.assertIn("ict_strategy", r_sc)
        finally:
            cfg.MAJOR_SWEEP_STRICT = orig_strict

    def test_04_all_routes_block_track_a_and_research_in_scalper_only(self):
        fake_track_a_approved = {
            "approved": True,
            "symbol": "XAUUSD",
            "side": "BUY",
            "grade": "GRADE A",
            "key": "BUY:9999999",
            "decision": "APPROVED GRADE A",
            "strategy_id": "SWEEP_MSS_FVG_RETEST",
            "agent_1": {"passed": True, "session": {"name": "NY", "blocked": False}, "macro_news": {"blocked": False}},
            "agent_3": {"data_ok": True, "tradable": True, "grade": "GRADE A", "atr_1h": 15.0, "mss_reason": "MSS ok", "sweep_reason": "Sweep ok"},
            "agent_4": {"risk_pass": True, "entry": 4000.0, "sl": 3990.0, "tp1": 4020.0, "tp2": 4035.0, "sl_distance": 10.0, "lot": 0.01, "units": 1, "risk_usd": 10.0, "net_rr_tp1": 2.0, "order_type": "MARKET"},
            "ict_strategy": {"primary_strategy": "SWEEP_MSS_FVG_RETEST", "score": 82, "score_pass": True},
        }
        fake_scalper_approved = {
            "approved": True,
            "actionable": True,
            "strategy_id": "S1_M5_DISP_ACTIVE",
            "production_config": "SCALPER_ONLY",
            "symbol": "XAUUSD",
            "side": "BUY",
            "grade": "V4_SCALPER",
            "trigger_type": "SCALPER_M5_DISP_BUY",
            "source": "AGENT_10_SCALPER",
            "key": "SCALPER_S1_BUY_1799999999",
            "decision": "APPROVED V4_SCALPER (BUY)",
            "entry": 4000.0,
            "sl": 3990.0,
            "tp1": 4015.0,
            "tp2": 4025.0,
            "order_type": "MARKET",
            "swing_plan": {"entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "tp2": 4025.0, "order_type": "MARKET", "lot": 0.01, "sl_dist": 10.0},
            "agent_1": {"passed": True, "session": {"name": "NY", "blocked": False}, "macro_news": {"blocked": False}},
            "agent_3": {"data_ok": True, "tradable": True, "grade": "V4_SCALPER", "atr_1h": 15.0, "mss_reason": "M5 disp", "sweep_reason": "M5 disp"},
            "agent_4": {"risk_pass": True, "entry": 4000.0, "sl": 3990.0, "tp1": 4015.0, "tp2": 4025.0, "sl_distance": 10.0, "lot": 0.01, "units": 1, "risk_usd": 10.0, "net_rr_tp1": 1.5, "order_type": "MARKET"},
            "ict_strategy": {"primary_strategy": "S1_M5_DISP_ACTIVE", "score": 80, "score_pass": True},
        }
        fake_research = dict(fake_track_a_approved, strategy_id="INTRADAY_TRANSITION", ict_strategy={"primary_strategy": "INTRADAY_TRANSITION", "score": 80})

        # 1. Telegram route blocks Track A & Research, allows S1_M5_DISP_ACTIVE
        with mock.patch.object(tg, "send_alert", return_value=True) as m_tg:
            self.assertFalse(tg.notify_signal(fake_track_a_approved))
            self.assertFalse(tg.notify_signal(fake_research))
            m_tg.assert_not_called()
            self.assertTrue(tg.notify_signal(fake_scalper_approved))
            m_tg.assert_called_once()

        # 2. V3 fast signal evaluator is disabled across all modes
        src_demo = mc.DemoSource(seed=7, scenario="bull_setup")
        self.assertIsNone(les.evaluate_v3_fast_signal(src_demo))

        # 3. forward_test refuses Track A even if mocked approved, includes production_config in reports
        ft_dir = os.path.join(self._tmp.name, "ft_out")
        ft_state = os.path.join(ft_dir, "st.json")
        with mock.patch.object(agent_scalper, "evaluate_scalper_signal", return_value=None):
            with mock.patch.object(coord, "audit_trade_setup", return_value=dict(fake_track_a_approved)):
                ft_res = forward_test.run_forward_test(
                    minutes=1, dry_run_mock=True, state_path=ft_state, out_dir=ft_dir, source_override=src_demo
                )
        self.assertTrue(ft_res["ok"])
        self.assertEqual(ft_res["summary"]["production_config"], "SCALPER_ONLY")
        self.assertEqual(ft_res["summary"]["unique_approved"], 0)
        self.assertIn("SCALPER_ONLY", open(ft_res["json_path"].replace(".json", ".md"), encoding="utf-8").read())

        # 4. gold_scanner.scan_once blocks mocked Track A in SCALPER_ONLY (no log / no Telegram)
        with mock.patch.object(agent_scalper, "evaluate_scalper_signal", return_value=None):
            with mock.patch.object(coord, "audit_trade_setup", return_value=dict(fake_track_a_approved)):
                with mock.patch.object(tg, "send_alert") as m_tg_gs:
                    gs.scan_once(src_demo, ignore_time=True, verbose=False)
                    m_tg_gs.assert_not_called()
        self.assertFalse(os.path.exists(coord.JOURNAL))

        # 5. gold_ui_server.validate_manual_order & perform_scan block mocked Track A in SCALPER_ONLY
        with mock.patch.object(agent_scalper, "evaluate_scalper_signal", return_value=None):
            with mock.patch.object(coord, "audit_trade_setup", return_value=dict(fake_track_a_approved)):
                ok_m, err_m, _, _ = ui_srv.validate_manual_order(src_demo, "BUY", 0.01)
                self.assertFalse(ok_m)
                self.assertIn("SCALPER_ONLY", err_m)

        orig_src = ui_srv.current_source
        orig_stype = ui_srv.desk_state.get("source_type")
        try:
            ui_srv.current_source = src_demo
            ui_srv.desk_state["source_type"] = "demo"
            ui_srv.desk_state["active_signal"] = None
            with mock.patch.object(agent_scalper, "evaluate_scalper_signal", return_value=None):
                with mock.patch.object(coord, "audit_trade_setup", return_value=dict(fake_track_a_approved)):
                    with mock.patch.object(tg, "send_alert") as m_tg_ui:
                        ui_srv.perform_scan()
                        m_tg_ui.assert_not_called()
            self.assertIsNone(ui_srv.desk_state.get("active_signal"))
            self.assertEqual(ui_srv.desk_state.get("production_config"), "SCALPER_ONLY")

            # Now confirm S1_M5_DISP_ACTIVE CAN become actionable in perform_scan under SCALPER_ONLY
            with mock.patch.object(agent_scalper, "evaluate_scalper_signal", return_value=dict(fake_scalper_approved)):
                with mock.patch.object(tg, "send_alert") as m_tg_ui2:
                    ui_srv.perform_scan()
                    m_tg_ui2.assert_called_once()
            self.assertEqual((ui_srv.desk_state.get("active_signal") or {}).get("strategy_id"), "S1_M5_DISP_ACTIVE")
        finally:
            ui_srv.desk_state["active_signal"] = None
            ui_srv.desk_state["scalper_signal"] = None
            ui_srv.desk_state["source_type"] = orig_stype or "auto"
            ui_srv.current_source = orig_src

    def test_05_resume_identity_includes_and_enforces_production_config(self):
        fp = forward_test.compute_config_fingerprint("SCALPER_ONLY")
        self.assertNotEqual(fp, forward_test.compute_config_fingerprint("COORDINATOR_ONLY"))
        saved = {
            "source_class": "VERIFIED_OANDA_PRACTICE",
            "is_simulated": False,
            "account_id": "101-001-999",
            "instrument": "XAUUSD",
            "strategy_version": getattr(cfg, "STRATEGY_VERSION", "v4.1"),
            "config_fingerprint": fp,
            "production_config": "SCALPER_ONLY",
            "last_observed_ts": 1000.0,
            "signals": {},
        }
        # Same config succeeds
        res_ok = forward_test._validate_resume_identity(
            dict(saved), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
            instrument="XAUUSD", strategy_version=saved["strategy_version"],
            config_fingerprint=fp, production_config="SCALPER_ONLY", now_ts=1010.0,
        )
        self.assertFalse(res_ok["gap_detected"])

        # Mismatched production_config fails
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                dict(saved), "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument="XAUUSD", strategy_version=saved["strategy_version"],
                config_fingerprint=fp, production_config="COMBINED", now_ts=1010.0,
            )

        # Missing production_config in saved state fails
        no_cfg = dict(saved)
        no_cfg.pop("production_config")
        with self.assertRaises(ValueError):
            forward_test._validate_resume_identity(
                no_cfg, "VERIFIED_OANDA_PRACTICE", False, "101-001-999",
                instrument="XAUUSD", strategy_version=saved["strategy_version"],
                config_fingerprint=fp, production_config="SCALPER_ONLY", now_ts=1010.0,
            )

    def test_06_replay_cache_guard_covers_all_dependencies_and_production_config(self):
        self.assertGreaterEqual(len(rcg.TRACKED_SOURCE_FILES), 25)
        self.assertIn("production_policy.py", rcg.TRACKED_SOURCE_FILES)
        self.assertIn("agent_scalper.py", rcg.TRACKED_SOURCE_FILES)
        self.assertIn("replay_backtest.py", rcg.TRACKED_SOURCE_FILES)

        sample = {
            "recent_40d": {"meta": {"start_utc": "A", "end_utc": "B", "total_m5_bars": 23914}},
            "historical_18m": {"meta": {"start_utc": "C", "end_utc": "D", "total_m5_bars": 109656}},
        }
        manifest = rcg.build_cache_manifest(sample)
        self.assertEqual(manifest["production_config"], "SCALPER_ONLY")
        self.assertTrue(manifest["strategy_version_frozen"])
        sample["cache_manifest"] = manifest
        self.assertTrue(rcg.validate_replay_cache(sample)["valid"])

        tampered = json.loads(json.dumps(sample))
        tampered["cache_manifest"]["production_config"] = "COMBINED"
        with self.assertRaises(ValueError):
            rcg.validate_replay_cache(tampered)

    def test_07_live_entry_scanner_and_scalper_enforce_gates_on_blocked_market(self):
        # 1. Verify live_entry_scanner.run_daemon does NOT call evaluate_scalper_signal with ignore_time=True
        les_src = open(os.path.join(HERE, "live_entry_scanner.py"), encoding="utf-8").read()
        self.assertNotIn("evaluate_scalper_signal(src, trend_4h=cached_trend4h, atr_1h=cached_atr1h, ignore_time=True", les_src)
        self.assertIn("ignore_time=False", les_src)

        # Construct valid bullish M5 displacement setup
        t0 = 1796000000
        m5 = {
            "time": [t0 + i * 300 for i in range(12)],
            "open": [3600.0] * 11 + [3601.0],
            "high": [3603.0] * 11 + [3612.5],
            "low": [3599.0] * 11 + [3600.5],
            "close": [3601.0] * 11 + [3612.0],
            "vol": [100.0] * 12,
        }
        m15 = {
            "time": [t0 + i * 900 for i in range(25)],
            "open": [3600.0] * 25,
            "high": [3602.0] * 25,
            "low": [3598.0] * 25,
            "close": [3600.0] * 25,
            "vol": [500.0] * 24 + [700.0],
        }
        h1 = {"time": [t0 + i * 3600 for i in range(60)], "open": [3600.0] * 60, "high": [3615.0] * 60, "low": [3600.0] * 60, "close": [3605.0] * 60, "vol": [1000.0] * 60}
        h4 = {"time": [t0 + i * 14400 for i in range(220)], "open": [3600.0] * 220, "high": [3615.0] * 220, "low": [3595.0] * 220, "close": [3605.0] * 220, "vol": [5000.0] * 220}

        class _TickSrc:
            symbol = "XAUUSD"
            is_demo = True
            def __init__(self, tick, is_delayed=False):
                self._tick = tick
                self.is_delayed = is_delayed
            def get_tick(self):
                return self._tick
            def get_rates(self, tf, n):
                if tf == "M5": return {k: v[-n:] for k, v in m5.items()}
                if tf == "M15": return {k: v[-n:] for k, v in m15.items()}
                if tf == "H1": return {k: v[-n:] for k, v in h1.items()}
                if tf == "H4": return {k: v[-n:] for k, v in h4.items()}
                return {}

        # Baseline valid tick passes when ignore_time=True
        ok_src = _TickSrc({"bid": 3607.1, "ask": 3607.4, "age_sec": 0.0})
        self.assertIsNotNone(agent_scalper.evaluate_scalper_signal(ok_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=True))

        # Stale quote, wide spread, and crossed quote MUST fail closed even when ignore_time=True
        stale_src = _TickSrc({"bid": 3607.1, "ask": 3607.4, "age_sec": 999.0})
        wide_src = _TickSrc({"bid": 3607.1, "ask": 3612.0, "age_sec": 0.0})
        crossed_src = _TickSrc({"bid": 3608.0, "ask": 3607.5, "age_sec": 0.0})
        self.assertIsNone(agent_scalper.evaluate_scalper_signal(stale_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=True))
        self.assertIsNone(agent_scalper.evaluate_scalper_signal(wide_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=True))
        self.assertIsNone(agent_scalper.evaluate_scalper_signal(crossed_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=True))

        # Blocked calendar/news, emergency stop, and delayed feed MUST block when ignore_time=False
        import advanced_desk_engine as ade
        delayed_src = _TickSrc({"bid": 3607.1, "ask": 3607.4, "age_sec": 0.0}, is_delayed=True)
        gated = mc.gate_audit(delayed_src, {"approved": True, "decision": "APPROVED"})
        self.assertFalse(gated["approved"])

        with mock.patch.object(ade, "is_emergency_stop_active", return_value=True):
            self.assertIsNone(agent_scalper.evaluate_scalper_signal(ok_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=False))

        with mock.patch.object(ade, "check_entry_gates", return_value={"allowed": False, "blocked_by": ["NEWS_BLACKOUT"], "reasons": ["NFP blackout"]}):
            self.assertIsNone(agent_scalper.evaluate_scalper_signal(ok_src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=False))

    def test_08_conflicting_malformed_and_spoofed_strategy_identity_rejected(self):
        # 1. Spoofed strategy_id='S1_M5_DISP_ACTIVE' paired with Track A / V3 / Research markers MUST fail closed
        spoof_track_a = {
            "approved": True,
            "strategy_id": "S1_M5_DISP_ACTIVE",
            "key": "BUY:1796000000",
            "ict_strategy": {"primary_strategy": "SWEEP_MSS_FVG_RETEST"},
        }
        ok1, sid1, rsn1 = pp.is_signal_actionable(spoof_track_a)
        self.assertFalse(ok1)
        self.assertEqual(sid1, "CONFLICTING")
        self.assertIn("FAIL_CLOSED_IDENTITY_CONFLICT", rsn1)
        self.assertFalse(tg.notify_signal(spoof_track_a))

        spoof_v3 = {
            "approved": True,
            "strategy_id": "S1_M5_DISP_ACTIVE",
            "trigger_type": "M5_FAST_DISPLACEMENT_BUY",
            "grade": "V3_M5_SNIPER",
        }
        ok2, sid2, _ = pp.is_signal_actionable(spoof_v3)
        self.assertFalse(ok2)
        self.assertEqual(sid2, "CONFLICTING")

        # 2. Missing identity metadata MUST fail closed
        missing_id = {"approved": True, "side": "BUY"}
        ok3, sid3, _ = pp.is_signal_actionable(missing_id)
        self.assertFalse(ok3)
        self.assertEqual(sid3, "UNKNOWN")

        # 3. Malformed sub-fields MUST fail closed
        malformed = {"approved": True, "strategy_id": "S1_M5_DISP_ACTIVE", "ict_strategy": "not-a-dict"}
        ok4, sid4, _ = pp.is_signal_actionable(malformed)
        self.assertFalse(ok4)
        self.assertEqual(sid4, "MALFORMED")

        # 4. policy_blocked=True MUST fail closed even if approved=True
        p_blocked = {"approved": True, "strategy_id": "S1_M5_DISP_ACTIVE", "policy_blocked": True}
        ok5, sid5, _ = pp.is_signal_actionable(p_blocked)
        self.assertFalse(ok5)
        self.assertEqual(sid5, "POLICY_BLOCKED")

    def test_09_forward_test_graceful_stop_sentinel_persists_state_and_reports(self):
        ft_dir = os.path.join(self._tmp.name, "ft_graceful")
        ft_state = os.path.join(ft_dir, "st.json")
        sentinel = os.path.join(ft_dir, forward_test.STOP_SENTINEL_NAME)
        os.makedirs(ft_dir, exist_ok=True)
        # Write a stale sentinel beforehand to prove startup clears stale sentinels
        with open(sentinel, "w", encoding="utf-8") as f:
            f.write("stale\n")

        def _trigger_graceful_stop():
            time.sleep(0.6)
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write("stop\n")

        t = threading.Thread(target=_trigger_graceful_stop, daemon=True)
        t.start()
        src_demo = mc.DemoSource(seed=7, scenario="bull_setup")
        ft_res = forward_test.run_forward_test(
            minutes=1,
            dry_run_mock=True,
            state_path=ft_state,
            out_dir=ft_dir,
            source_override=src_demo,
        )
        t.join(timeout=2.0)

        self.assertTrue(ft_res["ok"])
        self.assertEqual(ft_res["status"], "STOPPED_SIGNAL")
        self.assertTrue(os.path.exists(ft_state))
        with open(ft_state, encoding="utf-8") as f:
            saved_state = json.load(f)
        self.assertEqual(saved_state["status"], "STOPPED_SIGNAL")
        self.assertEqual(saved_state["production_config"], "SCALPER_ONLY")

        jpath = ft_res["json_path"]
        cpath = ft_res["csv_path"]
        mpath = jpath.replace(".json", ".md")
        for p in (jpath, cpath, mpath):
            self.assertTrue(os.path.exists(p), f"Expected persisted report: {p}")
            self.assertGreater(os.path.getsize(p), 0)
        self.assertFalse(os.path.exists(sentinel))


if __name__ == "__main__":
    unittest.main()
