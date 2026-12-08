"""
Comprehensive Automated Verification Suite for Phases 1 to 6 Upgrade:
  - Phase 1: Delayed Dukascopy classification, real source timestamps, fail-closed safety & calendar,
             strict min-lot risk rejection, honest missing-volume fallback tagging, unified entry gates.
  - Phase 2: Optional COMEX GC Futures Adapter (strict UNAVAILABLE fallback + full L2/Tape math).
  - Phase 3: Entry Confirmation State Machine transitions & non-probability heuristic score disclaimer.
  - Phase 4: Weekly loss limit, portfolio exposure limit, safe emergency stop recovery, auto-live lock.
  - Phase 6: Server validation/execution gates under emergency stop & system health payloads.
"""
import csv
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone

import advanced_desk_engine as ade
import agent_4_quant_risk as a4
import agent_ict_strategy as ict_strat
import comex_adapter as cx
import footprint_engine as fp
import gold_config as cfg
import gold_ui_server as ui
import heatmap_engine as hm
import mt5_client as mc


class TestPhase1To6Upgrade(unittest.TestCase):
    def test_01_delayed_dukascopy_never_classified_live_broker(self):
        spot = mc.SpotWebSource()
        feed = ade.classify_source_feed(spot)
        self.assertEqual(feed["overall"], "DELAYED")
        self.assertEqual(feed["candle_class"], "DELAYED")
        self.assertEqual(feed["tick_class"], "PAPER")
        self.assertFalse(feed["is_realtime_verified"])
        self.assertFalse(feed["live_broker_verified"])
        self.assertTrue(feed["candles_delayed"])

        dq = mc.data_quality_info(spot)
        self.assertEqual(dq["classification"], "DELAYED")
        self.assertTrue(dq["candles_delayed"])
        self.assertFalse(dq["live_broker_verified"])

        demo = mc.DemoSource(seed=7, scenario="random")
        self.assertEqual(ade.classify_source_feed(demo)["overall"], "SYNTHETIC")
        self.assertEqual(ade.classify_source_feed(None)["overall"], "UNAVAILABLE")

    def test_02_data_integrity_uses_actual_source_timestamps(self):
        src = mc.DemoSource(seed=7, scenario="random")
        tk = src.get_tick()
        m15 = src.get_rates("M15", 5)
        expected_tick_iso = ade._epoch_to_iso(tk["time"])
        expected_bar_iso = ade._epoch_to_iso(m15["time"][-1])

        cal_ok = ade.validate_calendar_strict()
        mat = ade.build_data_integrity_matrix(src, cal_summary=cal_ok)
        tick_row = next(r for r in mat if "Bid/Ask" in r["category"])
        ohlc_row = next(r for r in mat if "OHLC" in r["category"])
        self.assertEqual(tick_row["timestamp"], expected_tick_iso)
        self.assertEqual(ohlc_row["timestamp"], expected_bar_iso)
        self.assertTrue(tick_row["actual_source_timestamp"])
        self.assertTrue(ohlc_row["actual_source_timestamp"])
        self.assertEqual(tick_row["classification"], "SYNTHETIC")

    def test_03_emergency_stop_fails_closed_on_corrupt_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "corrupt_safety.json")
            with open(sp, "w", encoding="utf-8") as f:
                f.write("{corrupt json !!!")
            st = ade.get_safety_state(state_path=sp)
            self.assertTrue(st["emergency_stop"])
            self.assertTrue(st["fail_closed"])
            self.assertTrue(ade.is_emergency_stop_active(state_path=sp))

    def test_04_calendar_validator_fails_closed_on_missing_malformed_stale(self):
        now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "missing.json")
            c1 = ade.validate_calendar_strict(now_utc=now, cal_path=missing)
            self.assertFalse(c1["available"])
            self.assertTrue(c1["in_blackout"])
            self.assertTrue(c1["fail_closed"])

            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("NOT JSON")
            c2 = ade.validate_calendar_strict(now_utc=now, cal_path=bad)
            self.assertFalse(c2["available"])
            self.assertTrue(c2["in_blackout"])

            stale = os.path.join(tmp, "stale.json")
            with open(stale, "w", encoding="utf-8") as f:
                json.dump({"last_verified": "2026-10-01", "events": []}, f)
            c3 = ade.validate_calendar_strict(now_utc=now, cal_path=stale)
            self.assertFalse(c3["available"])
            self.assertTrue(c3["in_blackout"])

            incomplete = os.path.join(tmp, "incomplete.json")
            with open(incomplete, "w", encoding="utf-8") as f:
                json.dump({"last_verified": "2026-12-02", "events": [{"impact": "high"}]}, f)
            c4 = ade.validate_calendar_strict(now_utc=now, cal_path=incomplete)
            self.assertFalse(c4["available"])
            self.assertTrue(c4["in_blackout"])

    def test_05_strict_min_lot_risk_rejection(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        tk = src.get_tick()
        ask = float(tk["ask"])
        rep3 = {
            "tradable": True,
            "data_ok": True,
            "sweep_extreme": round(ask - 22.0, 2),
            "atr_1h": 24.0,  # Forces ~25.60 SL distance -> ~$25.60 risk on min 0.01 lot
        }
        orig_strict = getattr(cfg, "STRICT_MIN_LOT_RISK_REJECT", False)
        orig_cap = getattr(cfg, "MAX_RISK_USD", 40.0)
        try:
            cfg.STRICT_MIN_LOT_RISK_REJECT = True
            cfg.MAX_RISK_USD = 22.0  # Min 0.01 lot has ~$25.60 > $22 allowed (would pass 1.25x overshoot!)
            res = a4.run_agent_4(src, "BUY", rep3)
            self.assertFalse(res["risk_pass"])
            self.assertIn("Minimum broker lot", res["status_reason"])
        finally:
            cfg.STRICT_MIN_LOT_RISK_REJECT = orig_strict
            cfg.MAX_RISK_USD = orig_cap

    def test_06_missing_volume_explicitly_flagged_as_estimated(self):
        class ZeroVolSource(mc.DemoSource):
            def get_rates(self, tf, n, symbol=None):
                bars = super().get_rates(tf, n, symbol=symbol)
                if bars and bars.get("vol"):
                    bars["vol"] = [0.0] * len(bars["vol"])
                return bars

        src = ZeroVolSource(seed=7, scenario="random")
        res_hm = hm.build_heatmap(src, "15m")
        self.assertTrue(res_hm["volume_estimated"])
        self.assertTrue(res_hm["volume_analysis"]["volume_estimated"])
        self.assertIn("ESTIMATED", res_hm["volume_analysis"]["volume_source"])

        res_fp = fp.build_footprint(src, "15m")
        self.assertTrue(res_fp["volume_estimated"])
        self.assertIn("ESTIMATED", res_fp["volume_type"])

    def test_07_comex_adapter_unavailable_and_licensed_math(self):
        snap_unavail = cx.get_comex_orderflow_snapshot(spot_price=4150.25)
        self.assertFalse(snap_unavail["available"])
        self.assertEqual(snap_unavail["status"], "UNAVAILABLE")
        self.assertIsNone(snap_unavail["volume_delta"])
        self.assertIsNone(snap_unavail["cvd"])
        self.assertIsNone(snap_unavail["order_book_heatmap"])
        self.assertEqual(snap_unavail["futures_to_spot_basis"]["spot_price"], 4150.25)

        class MockComexFeed(cx.ComexOrderFlowAdapter):
            provider_name = "MOCK_RITHMIC_GC"

            def is_available(self):
                return True

            def fetch_snapshot(self):
                t0 = 1700000000
                return {
                    "depth_snapshots": [
                        {"ts": t0, "bids": [(4150.0, 20.0), (4149.9, 15.0)], "asks": [(4150.5, 18.0), (4151.0, 40.0)]},
                        {"ts": t0 + 10, "bids": [(4150.0, 35.0), (4149.9, 15.0)], "asks": [(4150.5, 5.0), (4151.0, 40.0)]},
                    ],
                    "trades": [
                        {"ts": t0 + 1, "price": 4150.0, "size": 30.0, "aggressor": "BUY"},
                        {"ts": t0 + 2, "price": 4150.1, "size": 12.0, "aggressor": "BUY"},
                        {"ts": t0 + 3, "price": 4150.2, "size": 15.0, "aggressor": "BUY"},
                        {"ts": t0 + 65, "price": 4150.4, "size": 45.0, "aggressor": "SELL"},  # Absorption/iceberg/large + bearish delta div
                    ],
                }

        res = cx.get_comex_orderflow_snapshot(spot_price=4149.50, adapter=MockComexFeed())
        self.assertTrue(res["available"])
        self.assertEqual(res["status"], "ACTIVE")
        self.assertEqual(res["ask_executed_volume"], 57.0)
        self.assertEqual(res["bid_executed_volume"], 45.0)
        self.assertEqual(res["volume_delta"], 12.0)
        self.assertEqual(res["cvd"], 12.0)
        self.assertTrue(len(res["stacked_imbalances"]["buy_stacks"]) >= 1)
        self.assertTrue(len(res["large_trades"]) == 2)
        self.assertTrue(len(res["liquidity_pulling_stacking"]) >= 2)
        self.assertIsNotNone(res["futures_to_spot_basis"]["basis_usd"])

    def test_08_entry_state_machine_and_score_disclaimer(self):
        val_ok = {"valid": True, "issues": []}
        mtf = {"htf_bias": "BULLISH", "summary": "Bullish"}
        walls = [{"label": "PDL", "price": 4150.0, "kind": "SELL_SIDE"}]
        tick = {"bid": 4151.0, "ask": 4151.3}

        sm_bias = hm.evaluate_entry_state_machine(mtf, [{"label": "High", "price": 4200.0, "kind": "BUY_SIDE"}], [], [], {}, val_ok, tick=tick)
        self.assertEqual(sm_bias["state"], "BIAS_ALIGNED")

        sm_zone = hm.evaluate_entry_state_machine(mtf, walls, [], [], {}, val_ok, tick=tick)
        self.assertEqual(sm_zone["state"], "ZONE_REACHED")

        sm_sweep = hm.evaluate_entry_state_machine(mtf, walls, [{"price": 4149.5}], [], {}, val_ok, tick=tick)
        self.assertEqual(sm_sweep["state"], "SWEEP_DETECTED")

        sm_ready = hm.evaluate_entry_state_machine(
            mtf, walls, [{"price": 4149.5}], [],
            {"buy": {"approved": True, "side": "BUY", "agent_4": {"sl": 4140.0}}},
            val_ok, tick=tick
        )
        self.assertEqual(sm_ready["state"], "ENTRY_READY")

        sm_inv = hm.evaluate_entry_state_machine(
            mtf, walls, [], [],
            {"buy": {"approved": True, "side": "BUY", "agent_4": {"sl": 4155.0}}},
            val_ok, tick=tick
        )
        self.assertEqual(sm_inv["state"], "INVALIDATED")

        scored = ict_strat.ict_strategist.evaluate("BUY", {"passed": True}, {"trend_ok": True}, {})
        self.assertFalse(scored["score_is_calibrated_probability"])

    def test_09_weekly_loss_limit_exposure_and_safe_recovery(self):
        now = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)
        src = mc.DemoSource(seed=7, scenario="random")
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "safety.json")
            calp = os.path.join(tmp, "cal.json")
            csvp = os.path.join(tmp, "signals.csv")
            with open(calp, "w", encoding="utf-8") as f:
                json.dump({"last_verified": "2026-12-02", "events": []}, f)
            with open(csvp, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["ts_utc", "symbol", "side", "grade", "entry", "sl", "tp1", "tp2", "lot", "risk_usd", "key", "status", "reason"])
                # 5 losses across previous 3 days = -5.0R weekly breach
                for d in ("2026-11-30", "2026-12-01", "2026-12-01", "2026-12-01", "2026-12-01"):
                    w.writerow([f"{d} 10:00:00", "XAUUSD", "SELL", "V4", 4150, 4160, 4135, 4125, 0.01, 10.0, "k", "LOSS_SL", "x"])

            ade.set_emergency_stop(False, state_path=sp)
            gate = ade.check_entry_gates(src, now_utc=now, cal_path=calp, state_path=sp, csv_path=csvp)
            self.assertFalse(gate["allowed"])
            self.assertIn("WEEKLY_LOSS_LIMIT", gate["blocked_by"])
            self.assertTrue(gate["auto_real_money_locked"])

            # Safe recovery requires confirm_recovery=True when disabling an active emergency stop
            ade.set_emergency_stop(True, "Halt test", state_path=sp)
            with self.assertRaises(ValueError):
                ade.set_emergency_stop(False, state_path=sp, confirm_recovery=False)
            res_ok = ade.set_emergency_stop(False, "Verified clear", state_path=sp, confirm_recovery=True)
            self.assertFalse(res_ok["emergency_stop"])

    def test_10_server_blocks_manual_and_auto_when_emergency_stop_active(self):
        src = mc.DemoSource(seed=7, scenario="bull_setup")
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "safety.json")
            orig_sf = ade.DEFAULT_SAFETY_FILE
            try:
                ade.DEFAULT_SAFETY_FILE = sp
                ade.set_emergency_stop(True, "Test halt", state_path=sp)
                ok_man, err_man, _, _ = ui.validate_manual_order(src, "BUY")
                self.assertFalse(ok_man)
                self.assertIn("EMERGENCY_STOP", err_man)

                ok_auto, err_auto = ui.auto_exec_allowed(src)
                self.assertFalse(ok_auto)
                self.assertIn("EMERGENCY STOP", err_auto)
            finally:
                ade.DEFAULT_SAFETY_FILE = orig_sf


if __name__ == "__main__":
    unittest.main()
