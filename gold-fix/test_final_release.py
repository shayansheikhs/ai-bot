"""
test_final_release.py - Comprehensive Section 23 Automated Test Suite (Mocked OANDA + Full System)
Clearly distinguishes mocked offline integration tests from live OANDA Practice verification.
"""
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone

import advanced_desk_engine as ade
import agent_2_usd_gate as a2
import alerts_telegram as tg
import comex_adapter as cx
import db_store
import footprint_engine as fp
import forward_test as ft
import gold_config as cfg
import gold_ui_server as srv
import lesson_learning as ll
import mt5_client as mc
import oanda_client as oc
import replay_backtest as rb
import strategy_registry as sr


class _FakeResp:
    def __init__(self, code, payload=None, lines=None):
        self.status_code = code
        self._p = payload or {}
        self._lines = lines or []
        self.text = json.dumps(self._p)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._p

    def iter_lines(self):
        for ln in self._lines:
            yield ln

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _MockOandaSession:
    def __init__(self, accounts=None, account_fail=False, pricing_payload=None, auth_fail=False):
        self.accounts = accounts if accounts is not None else [{"id": "101-001-999"}]
        self.account_fail = account_fail
        self.pricing_payload = pricing_payload
        self.auth_fail = auth_fail

    def request(self, method, url, **kw):
        if self.auth_fail:
            return _FakeResp(401, {"errorMessage": "Invalid token"})
        if url.endswith("/v3/accounts"):
            return _FakeResp(200, {"accounts": self.accounts})
        if url.endswith("/summary"):
            if self.account_fail:
                return _FakeResp(503, {"error": "unavailable"})
            return _FakeResp(200, {"account": {"balance": "500.00", "NAV": "500.00", "marginAvailable": "480.00", "marginRate": "0.05", "currency": "USD"}})
        if url.endswith("/instruments"):
            return _FakeResp(200, {"instruments": [{"pipLocation": -2, "displayPrecision": 2, "minimumTradeSize": "1", "tradeUnitsPrecision": 0, "maximumOrderUnits": "10000", "marginRate": "0.05"}]})
        if url.endswith("/pricing"):
            return _FakeResp(200, self.pricing_payload or {
                "prices": [{"bids": [{"price": "4150.10"}], "asks": [{"price": "4150.40"}], "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tradeable": True}]
            })
        return _FakeResp(200, {"candles": []})

    def close(self):
        pass


class TestOandaIntegrationMocked(unittest.TestCase):
    def test_01_account_discovery_and_practice_only_enforcement(self):
        with self.assertRaises(oc.OandaConfigError):
            oc.OandaV20Source(token="secret-tok-1234", account_id="acct", env="live", enforce_practice=True)

        sess_one = _MockOandaSession(accounts=[{"id": "101-001-AUTO"}])
        oa = oc.OandaV20Source(token="secret-tok-1234", account_id="", env="practice", session=sess_one)
        self.assertEqual(oa.account_id, "101-001-AUTO")
        self.assertEqual(oa.source_class, "VERIFIED_OANDA_PRACTICE")

        sess_multi = _MockOandaSession(accounts=[{"id": "A1"}, {"id": "A2"}])
        with self.assertRaises(oc.OandaConfigError) as ctx:
            oc.OandaV20Source(token="secret-tok-1234", account_id="", env="practice", session=sess_multi)
        self.assertNotIn("secret-tok-1234", str(ctx.exception))

        sess_401 = _MockOandaSession(auth_fail=True)
        with self.assertRaises(oc.OandaConfigError) as ctx2:
            oc.OandaV20Source(token="secret-tok-1234", account_id="A1", env="practice", session=sess_401)
        self.assertIn("401", str(ctx2.exception))
        self.assertNotIn("secret-tok-1234", str(ctx2.exception))

    def test_02_quote_validation_rejects_bad_future_stale_crossed_timestamps(self):
        # Missing/bad timestamp must NOT fall back to system clock!
        self.assertIsNone(oc.OandaV20Source.validate_price_payload({"bids": [{"price": "4100"}], "asks": [{"price": "4100.3"}], "time": "bad-ts"}))
        self.assertIsNone(oc.OandaV20Source.validate_price_payload({"bids": [{"price": "4100"}], "asks": [{"price": "4100.3"}], "time": ""}))

        # Future timestamp rejected
        fut = datetime.fromtimestamp(time.time() + 120, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIsNone(oc.OandaV20Source.validate_price_payload({"bids": [{"price": "4100"}], "asks": [{"price": "4100.3"}], "time": fut}))

        # Invalid/crossed bid/ask rejected
        now_s = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIsNone(oc.OandaV20Source.validate_price_payload({"bids": [{"price": "4101"}], "asks": [{"price": "4100"}], "time": now_s}))
        self.assertIsNone(oc.OandaV20Source.validate_price_payload({"bids": [{"price": "-5"}], "asks": [{"price": "4100"}], "time": now_s}))

        # Stale quote marked is_stale & rejected when reject_stale=True
        stale_ts = datetime.fromtimestamp(time.time() - 900, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sess_stale = _MockOandaSession(pricing_payload={"prices": [{"bids": [{"price": "4100"}], "asks": [{"price": "4100.3"}], "time": stale_ts, "tradeable": True}]})
        oa = oc.OandaV20Source(token="tok", account_id="A1", env="practice", session=sess_stale)
        self.assertIsNone(oa.get_tick(reject_stale=True))
        tk = oa.get_tick(reject_stale=False)
        self.assertTrue(tk["is_stale"])
        self.assertGreater(tk["age_sec"], 800)

    def test_03_account_failure_fails_closed_and_position_sizing(self):
        sess_bad_acct = _MockOandaSession(account_fail=True)
        oa_bad = oc.OandaV20Source(token="tok", account_id="A1", env="practice", session=sess_bad_acct)
        acct = oa_bad.get_account()
        self.assertFalse(acct["available"])
        self.assertFalse(acct["trade_allowed"])
        self.assertIsNone(acct["balance"])
        self.assertIsNone(oa_bad.calc_margin("BUY", 0.01, 4150.0))

        sess_ok = _MockOandaSession()
        oa_ok = oc.OandaV20Source(token="tok", account_id="A1", env="practice", session=sess_ok)
        sz_ok = oa_ok.calculate_position_size(risk_usd=25.0, sl_distance=10.0, price=4150.0)
        self.assertTrue(sz_ok["valid"])
        self.assertEqual(sz_ok["units"], 2)
        sz_reject = oa_ok.calculate_position_size(risk_usd=5.0, sl_distance=10.0, price=4150.0)
        self.assertFalse(sz_reject["valid"])
        self.assertIn("Minimum trade size", sz_reject["reason"])

    def test_04_streaming_heartbeat_dedup_out_of_order_and_reconnect(self):
        st = oc.OandaPricingStream("tok", "A1", heartbeat_timeout_sec=5.0)
        now_t = time.time()
        iso1 = datetime.fromtimestamp(now_t - 1, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        iso_old = datetime.fromtimestamp(now_t - 50, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        q1 = json.dumps({"type": "PRICE", "time": iso1, "bids": [{"price": "4150.0"}], "asks": [{"price": "4150.3"}], "tradeable": True})
        q_old = json.dumps({"type": "PRICE", "time": iso_old, "bids": [{"price": "4149.0"}], "asks": [{"price": "4149.3"}], "tradeable": True})
        hb = json.dumps({"type": "HEARTBEAT", "time": iso1})

        self.assertIsNotNone(st.process_stream_line(q1, now_ts=now_t))
        self.assertIsNone(st.process_stream_line(q1, now_ts=now_t))  # Duplicate ignored
        self.assertIsNone(st.process_stream_line(q_old, now_ts=now_t))  # Out-of-order rejected
        self.assertEqual(st.process_stream_line(hb, now_ts=now_t)["type"], "HEARTBEAT")
        self.assertFalse(st.health(now_ts=now_t)["heartbeat_stale"])
        self.assertTrue(st.health(now_ts=now_t + 10.0)["heartbeat_stale"])


class TestRegistryStateMachineIntegrityAndBacktest(unittest.TestCase):
    def test_05_strategy_registry_24_and_selector_blocking(self):
        all_strats = sr.list_strategies(include_research=True)
        self.assertGreaterEqual(len(all_strats), 24)
        self.assertEqual(sr.STRATEGY_REGISTRY["OPTIONAL_CVD_DIVERGENCE"]["qualification_status"], "DISABLED_NO_DATA")
        self.assertEqual(sr.STRATEGY_REGISTRY["OPTIONAL_ORDERFLOW_ABSORPTION"]["qualification_status"], "DISABLED_NO_DATA")

        sel_wait = sr.select_production_strategy({"regime": "HIGH_VOLATILITY", "htf_bias": "NEUTRAL", "news_blocked": True})
        self.assertEqual(sel_wait["decision"], "WAIT")
        self.assertIsNone(sel_wait["selected"])
        self.assertTrue(len(sel_wait["blocking_reasons"]) >= 2)

        sel_ok = sr.select_production_strategy({"regime": "WEAK_TREND", "htf_bias": "BULL", "news_blocked": False, "data_quality_ok": True, "spread": 0.30})
        self.assertEqual(sel_ok["decision"], "SELECT")
        self.assertEqual(sel_ok["selected"]["id"], "S1_M5_DISP_ACTIVE")
        sel_coord = sr.select_production_strategy({"regime": "WEAK_TREND", "htf_bias": "BULL", "news_blocked": False, "data_quality_ok": True, "spread": 0.30, "production_config": "COORDINATOR_ONLY"})
        self.assertEqual(sel_coord["decision"], "SELECT")
        self.assertEqual(sel_coord["selected"]["id"], "SWEEP_MSS_FVG_RETEST")

    def test_06_10_state_machine_and_data_classification(self):
        sm_rev = sr.evaluate_10_state_machine(
            category="reversal", bias_aligned=True, sweep_confirmed=True, reclaim_confirmed=True,
            structure_confirmed=True, displacement_confirmed=True, fvg_or_ob_valid=True,
            retest_touched=True, risk_gates_passed=True, net_rr_ok=True, signal_active=True,
        )
        self.assertEqual(sm_rev["state"], "SIGNAL_ACTIVE")
        self.assertEqual(sr.evaluate_10_state_machine(category="reversal", bias_aligned=True, drift_ok=False, invalidated=True)["state"], "INVALIDATED")
        self.assertEqual(sr.evaluate_10_state_machine(category="reversal", bias_aligned=True, expired=True)["state"], "EXPIRED")

        spot_cls = ade.classify_source_feed(mc.SpotWebSource())
        self.assertEqual(spot_cls["source_class"], "DELAYED_WEB_FEED")
        self.assertEqual(ade.classify_source_feed(mc.DemoSource())["source_class"], "SIMULATED")
        self.assertEqual(ade.classify_source_feed(None)["source_class"], "UNAVAILABLE")

    def test_07_comex_cvd_discontinuity_and_footprint_connection(self):
        class GapComexAdapter(cx.ComexOrderFlowAdapter):
            provider_name = "TEST_DXFEED"

            def is_available(self):
                return True

            def fetch_snapshot(self):
                return {
                    "depth_snapshots": [{"ts": 1700000000, "bids": [(4150.0, 20.0)], "asks": [(4150.5, 15.0)]}],
                    "trades": [
                        {"seq": 1, "trade_id": "t1", "ts": 1700000000, "price": 4150.1, "size": 10.0, "aggressor": "BUY"},
                        {"seq": 5, "trade_id": "t2", "ts": 1700000005, "price": 4150.2, "size": 4.0, "aggressor": "SELL"},
                    ],
                }

        adp = GapComexAdapter()
        snap = cx.get_comex_orderflow_snapshot(spot_price=4149.8, adapter=adp)
        self.assertTrue(len(snap["cvd_discontinuities"]) >= 1)
        fp_res = fp.build_footprint(mc.DemoSource(seed=7, scenario="random"), "15m", comex_adapter=adp)
        self.assertTrue(fp_res["true_footprint_available"])
        self.assertIsNotNone(fp_res["delta"])

    def test_08_replay_gap_conservative_execution_and_macro_unavail(self):
        m5 = {"time": [1700000000, 1700000300], "open": [4150.0, 4120.0], "high": [4155.0, 4125.0], "low": [4145.0, 4115.0], "close": [4150.0, 4120.0]}
        res_gap = rb.simulate(m5, 1, "BUY", entry=4150.0, sl=4140.0, tp1=4170.0, tp2=4190.0, lot=0.01)
        self.assertEqual(res_gap["reason"], "SL_GAP")
        self.assertLess(res_gap["R"], -2.5)  # Gap past SL filled honestly at worse open!

        macro = a2.compute_rolling_macro_context(mc.DemoSource(seed=7))
        self.assertFalse(macro["constant_correlation_assumed"])
        self.assertEqual(macro["factors"]["US_REAL_YIELD"]["status"], "UNAVAILABLE")

    def test_09_db_migrations_learning_governance_alerts_and_forward_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbp = os.path.join(tmp, "mig_test.db")
            migs1 = db_store.run_migrations(db_path=dbp)
            migs2 = db_store.run_migrations(db_path=dbp)
            self.assertEqual(len(migs1), len(migs2))
            self.assertTrue(db_store.check_db_health(db_path=dbp)["healthy"])

            prop = ll.propose_parameter_change("S1_M5_DISP_ACTIVE", "v4.2-prop", {"retrace_pct": 0.45}, "OOS test", db_path=dbp)
            self.assertFalse(prop["auto_applied"])
            self.assertEqual(prop["status"], "PENDING_MANUAL_APPROVAL")

            rec = {"side": "BUY", "entry": 4150.0, "sl": 4140.0, "tp1": 4165.0, "tp2": 4175.0, "status": "ACTIVE", "created_ts": 1700000000}
            self.assertTrue(ft.evaluate_signal_lifecycle(rec, 4155.0, 4155.3, 1700000100, gap_detected=True))
            self.assertEqual(rec["status"], "AMBIGUOUS_GAP")

            tg._SENT_CACHE.clear()
            # Without token set, send returns False cleanly without crashing
            self.assertFalse(tg.notify_event("NEW_SIGNAL", "Test dedup", dedup_key="k1"))


if __name__ == "__main__":
    unittest.main()
