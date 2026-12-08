import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import alerts_email as em
import cloud_scan_and_paper as csp
import gold_config as cfg


class _FakeSrc:
    symbol = "XAUUSD"
    is_demo = False
    data_quality = "biquote_live"

    def __init__(self, m5, tick):
        self._m5 = m5
        self._tick = tick

    def get_tick(self):
        return dict(self._tick)

    def get_rates(self, tf, count):
        if tf == "M5":
            return self._m5
        return {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}


def _m5_bars(rows):
    return {
        "time": [r[0] for r in rows],
        "open": [r[1] for r in rows],
        "high": [r[2] for r in rows],
        "low": [r[3] for r in rows],
        "close": [r[4] for r in rows],
        "vol": [1000.0 for _ in rows],
    }


def _fake_s1_signal(ts, entry=3776.0, sl=3766.0, tp1=3791.0, tp2=3801.0, sl_dist=10.0):
    return {
        "approved": True,
        "actionable": True,
        "strategy_id": "S1_M5_DISP_ACTIVE",
        "key": f"SCALPER_S1_BUY_{ts}",
        "side": "BUY",
        "grade": "V4_SCALPER",
        "agent_3": {"mss_reason": "M5 disp"},
        "agent_4": {
            "order_type": "LIMIT",
            "entry": entry,
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "sl_distance": sl_dist,
            "lot": 0.01,
            "risk_usd": sl_dist,
            "net_rr_tp1": 1.5,
        },
    }


class TestCloudScannerAndPaper(unittest.TestCase):
    def setUp(self):
        em._SENT_CACHE.clear()

    def test_real_money_permanently_disabled(self):
        self.assertFalse(bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)))

    def test_partial_be_v4_full_lifecycle_and_email_dispatch(self):
        with tempfile.TemporaryDirectory() as td:
            st_path = os.path.join(td, "cloud_paper_state.json")
            t0 = 1796740000
            m5_init = _m5_bars([
                (t0, 3770.0, 3772.0, 3769.0, 3771.0),
                (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0),
            ])
            tick = {"bid": 3780.0, "ask": 3780.14, "spread": 0.14, "market_state": "open", "is_stale": False, "time": t0 + 310}
            fake_sig = _fake_s1_signal(t0 + 300)

            with mock.patch("agent_scalper.evaluate_scalper_signal", return_value=fake_sig), \
                 mock.patch("alerts_telegram.notify_signal", return_value=True) as m_tg, \
                 mock.patch("alerts_whatsapp.notify_signal", return_value=True) as m_wa, \
                 mock.patch("alerts_email.notify_signal", return_value=True) as m_em, \
                 mock.patch("alerts_telegram.notify_outcome", return_value=True), \
                 mock.patch("alerts_whatsapp.notify_outcome", return_value=True), \
                 mock.patch("alerts_email.notify_outcome", return_value=True):
                res1 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_init, tick))
                self.assertEqual(res1["exit_policy"], "PARTIAL_BE_V4")
                self.assertEqual(res1["reason"], f"NEW_SIGNAL:{fake_sig['key']}")
                self.assertEqual(res1["active_trade"]["status"], "PENDING")
                # PARTIAL_BE_V4 overrides TP1=1.0R (3786.0), TP2=2.2R (3798.0), BE trigger=0.9R (3785.0), BE stop=+$0.30 (3776.30)
                self.assertEqual(res1["active_trade"]["tp1"], 3786.0)
                self.assertEqual(res1["active_trade"]["tp2"], 3798.0)
                self.assertEqual(res1["active_trade"]["be_trigger_price"], 3785.0)
                self.assertEqual(res1["active_trade"]["be_stop_price"], 3776.3)
                m_tg.assert_called_once()
                m_wa.assert_called_once()
                m_em.assert_called_once()

                # Bar 2: LIMIT filled @ 3776.0; single-pos guard keeps status OPEN
                m5_fill = _m5_bars(list(zip(m5_init["time"], m5_init["open"], m5_init["high"], m5_init["low"], m5_init["close"])) + [
                    (t0 + 600, 3779.0, 3780.0, 3775.5, 3778.0),
                ])
                res2 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_fill, tick))
                self.assertIn(f"FILLED:{fake_sig['key']}", res2["trade_events"])
                self.assertEqual(res2["active_trade"]["status"], "OPEN")
                self.assertTrue(res2["reason"].startswith("ACTIVE_TRADE_OPEN:"))

                # Bar 3: BE (3785) + TP1 (3786) + TP2 (3798) -> gross = 0.55*1.0 + 0.45*2.2 = 1.54R, net = 1.54 - 0.037 = 1.503R
                m5_tp = _m5_bars(list(zip(m5_fill["time"], m5_fill["open"], m5_fill["high"], m5_fill["low"], m5_fill["close"])) + [
                    (t0 + 900, 3778.0, 3800.0, 3777.5, 3799.0),
                ])
                res3 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_tp, tick))
                self.assertIsNone(res3["active_trade"])
                self.assertEqual(res3["stats"]["closed_count"], 1)
                self.assertEqual(res3["stats"]["wins"], 1)
                self.assertAlmostEqual(res3["stats"]["net_r"], 1.503, places=4)

                # Same signal key must NEVER re-enter
                res4 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_tp, tick))
                self.assertEqual(res4["reason"], f"DUPLICATE_KEY:{fake_sig['key']}")

    def test_partial_be_v4_early_be_save_and_tp1_then_be(self):
        with tempfile.TemporaryDirectory() as td:
            st_path = os.path.join(td, "cloud_paper_state.json")
            t0 = 1796740000
            m5_init = _m5_bars([(t0, 3770.0, 3772.0, 3769.0, 3771.0), (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0)])
            tick = {"bid": 3780.0, "ask": 3780.14, "spread": 0.14, "market_state": "open", "is_stale": False, "time": t0 + 310}
            fake_sig = _fake_s1_signal(t0 + 300)

            with mock.patch("agent_scalper.evaluate_scalper_signal", return_value=fake_sig), \
                 mock.patch("alerts_telegram.notify_signal", return_value=True), \
                 mock.patch("alerts_whatsapp.notify_signal", return_value=True), \
                 mock.patch("alerts_email.notify_signal", return_value=True):
                csp.run_once(state_path=st_path, src=_FakeSrc(m5_init, tick), exit_policy="PARTIAL_BE_V4")

            # Fill + push +0.92R (3785.2 -> triggers BE @ 3785.0 -> cur_sl=3776.30) + next bar reverses to 3774.0
            m5_bars = _m5_bars([
                (t0, 3770.0, 3772.0, 3769.0, 3771.0),
                (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0),
                (t0 + 600, 3779.0, 3780.0, 3775.5, 3778.0),   # fills
                (t0 + 900, 3778.0, 3785.2, 3777.0, 3784.0),   # reaches +0.92R (BE armed, < TP1 3786)
                (t0 + 1200, 3784.0, 3784.5, 3774.0, 3775.0),  # hits cur_sl 3776.30 -> BE_EXIT (+0.03R gross - 0.037R = -0.007R)
            ])
            res_be = csp.run_once(state_path=st_path, src=_FakeSrc(m5_bars, tick), exit_policy="PARTIAL_BE_V4")
            self.assertIn(f"BE_MOVED:{fake_sig['key']}", res_be["trade_events"])
            self.assertIn(f"BE_EXIT:{fake_sig['key']}", res_be["trade_events"])
            self.assertAlmostEqual(res_be["stats"]["net_r"], -0.007, places=4)

            # Now test TP1_THEN_BE: hits TP1 (3786.0) then reverses to BE stop (3776.30)
            st_path2 = os.path.join(td, "cloud_paper_state2.json")
            with mock.patch("agent_scalper.evaluate_scalper_signal", return_value=fake_sig):
                csp.run_once(state_path=st_path2, src=_FakeSrc(m5_init, tick), exit_policy="PARTIAL_BE_V4")
            m5_tp1_be = _m5_bars([
                (t0, 3770.0, 3772.0, 3769.0, 3771.0),
                (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0),
                (t0 + 600, 3779.0, 3780.0, 3775.5, 3778.0),   # fills
                (t0 + 900, 3778.0, 3787.0, 3777.0, 3786.5),   # hits BE + TP1 (3786.0)
                (t0 + 1200, 3786.5, 3787.0, 3775.0, 3776.0),  # hits cur_sl 3776.30 -> TP1_THEN_BE: gross 0.55*1.0 + 0.45*0.03 = 0.5635R
            ])
            res_tp1_be = csp.run_once(state_path=st_path2, src=_FakeSrc(m5_tp1_be, tick), exit_policy="PARTIAL_BE_V4")
            self.assertIn(f"TP1_HIT:{fake_sig['key']}", res_tp1_be["trade_events"])
            self.assertIn(f"TP1_THEN_BE:{fake_sig['key']}", res_tp1_be["trade_events"])
            self.assertAlmostEqual(res_tp1_be["stats"]["net_r"], 0.5265, places=4)

    def test_prod_forward_50_15r_breakeven_parity_fix(self):
        with tempfile.TemporaryDirectory() as td:
            st_path = os.path.join(td, "cloud_paper_state.json")
            t0 = 1796740000
            m5_init = _m5_bars([(t0, 3770.0, 3772.0, 3769.0, 3771.0), (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0)])
            tick = {"bid": 3780.0, "ask": 3780.14, "spread": 0.14, "market_state": "open", "is_stale": False, "time": t0 + 310}
            fake_sig = _fake_s1_signal(t0 + 300)

            with mock.patch("agent_scalper.evaluate_scalper_signal", return_value=fake_sig):
                res1 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_init, tick), exit_policy="PROD_FORWARD_50_15R")
                self.assertEqual(res1["exit_policy"], "PROD_FORWARD_50_15R")
                self.assertEqual(res1["active_trade"]["be_trigger_price"], 3786.0)
                self.assertEqual(res1["active_trade"]["tp1"], 3791.0)

            # Reaches +1.24R (3788.4, below TP1 3791.0) -> triggers BE @ 1.0R -> reverses to 3774 -> BE_EXIT (0.0R - 0.037R = -0.037R)
            m5_rev = _m5_bars([
                (t0, 3770.0, 3772.0, 3769.0, 3771.0),
                (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0),
                (t0 + 600, 3779.0, 3780.0, 3775.5, 3778.0),
                (t0 + 900, 3778.0, 3788.4, 3777.0, 3786.0),
                (t0 + 1200, 3786.0, 3786.0, 3774.0, 3775.0),
            ])
            res2 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_rev, tick), exit_policy="PROD_FORWARD_50_15R")
            self.assertIn(f"BE_MOVED:{fake_sig['key']}", res2["trade_events"])
            self.assertIn(f"BE_EXIT:{fake_sig['key']}", res2["trade_events"])
            self.assertAlmostEqual(res2["stats"]["net_r"], -0.037, places=4)

    def test_pre_entry_sl_invalidation_and_expiry(self):
        t0 = 1796740000
        state = csp._default_state()
        state["active_trade"] = {
            "key": "TEST_INV",
            "side": "BUY",
            "strategy_id": "S1_M5_DISP_ACTIVE",
            "order_type": "LIMIT",
            "status": "PENDING",
            "entry": 3780.0,
            "sl": 3770.0,
            "cur_sl": 3770.0,
            "tp1": 3790.0,
            "tp2": 3802.0,
            "sl_dist": 10.0,
            "tp1_hit": False,
            "be_moved": False,
            "wait_bars": 0,
            "held_bars": 0,
            "signal_bar_time": t0,
            "last_bar_checked": t0,
            "created_utc": "2026-12-08T16:00:00Z",
        }
        m5 = _m5_bars([(t0 + 300, 3782.0, 3782.0, 3768.0, 3769.0)])
        ev = csp.step_active_trade(state, m5, send_alerts=False)
        self.assertEqual(ev, ["INVALIDATED:TEST_INV"])
        self.assertIsNone(state["active_trade"])
        self.assertEqual(state["closed_trades"][0]["outcome"], "INVALIDATED")
        self.assertEqual(state["closed_trades"][0]["net_r"], 0.0)


if __name__ == "__main__":
    unittest.main()
