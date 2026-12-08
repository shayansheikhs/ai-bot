import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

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


class TestCloudScannerAndPaper(unittest.TestCase):
    def test_real_money_permanently_disabled(self):
        self.assertFalse(bool(getattr(cfg, "AUTO_EXEC_ALLOW_REAL_ACCOUNT", False)))

    def test_limit_fill_tp1_be_tp2_lifecycle_and_single_pos_guard(self):
        with tempfile.TemporaryDirectory() as td:
            st_path = os.path.join(td, "cloud_paper_state.json")
            t0 = 1796740000
            m5_init = _m5_bars([
                (t0, 3770.0, 3772.0, 3769.0, 3771.0),
                (t0 + 300, 3771.0, 3781.0, 3770.5, 3780.0),
            ])
            tick = {"bid": 3780.0, "ask": 3780.14, "spread": 0.14, "market_state": "open", "is_stale": False, "time": t0 + 310}
            src = _FakeSrc(m5_init, tick)

            fake_sig = {
                "approved": True,
                "actionable": True,
                "strategy_id": "S1_M5_DISP_ACTIVE",
                "key": f"SCALPER_S1_BUY_{t0 + 300}",
                "side": "BUY",
                "grade": "V4_SCALPER",
                "agent_3": {"mss_reason": "M5 disp"},
                "agent_4": {
                    "order_type": "LIMIT",
                    "entry": 3776.0,
                    "sl": 3766.0,
                    "tp1": 3791.0,
                    "tp2": 3801.0,
                    "sl_distance": 10.0,
                    "lot": 0.01,
                    "risk_usd": 10.0,
                    "net_rr_tp1": 1.5,
                },
            }

            with mock.patch("agent_scalper.evaluate_scalper_signal", return_value=fake_sig), \
                 mock.patch("alerts_telegram.notify_signal", return_value=True) as m_tg, \
                 mock.patch("alerts_whatsapp.notify_signal", return_value=True) as m_wa, \
                 mock.patch("alerts_telegram.notify_outcome", return_value=True):
                res1 = csp.run_once(state_path=st_path, src=src)
                self.assertEqual(res1["reason"], f"NEW_SIGNAL:{fake_sig['key']}")
                self.assertEqual(res1["active_trade"]["status"], "PENDING")
                m_tg.assert_called_once()
                m_wa.assert_called_once()

                # Bar 2: pullback fills LIMIT @ 3776.0; still only 1 active position -> no 2nd signal allowed
                m5_fill = _m5_bars(list(zip(m5_init["time"], m5_init["open"], m5_init["high"], m5_init["low"], m5_init["close"])) + [
                    (t0 + 600, 3779.0, 3780.0, 3775.5, 3778.0),
                ])
                res2 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_fill, tick))
                self.assertIn(f"FILLED:{fake_sig['key']}", res2["trade_events"])
                self.assertEqual(res2["active_trade"]["status"], "OPEN")
                self.assertTrue(res2["reason"].startswith("ACTIVE_TRADE_OPEN:"))

                # Bar 3: TP1 hit (3791) + TP2 hit (3801) -> +2.0R gross - 0.037R cost = +1.963R
                m5_tp = _m5_bars(list(zip(m5_fill["time"], m5_fill["open"], m5_fill["high"], m5_fill["low"], m5_fill["close"])) + [
                    (t0 + 900, 3778.0, 3802.0, 3777.5, 3800.0),
                ])
                res3 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_tp, tick))
                self.assertIsNone(res3["active_trade"])
                self.assertEqual(res3["stats"]["closed_count"], 1)
                self.assertEqual(res3["stats"]["wins"], 1)
                self.assertAlmostEqual(res3["stats"]["net_r"], 1.963, places=4)

                # Same signal key must NEVER re-enter
                res4 = csp.run_once(state_path=st_path, src=_FakeSrc(m5_tp, tick))
                self.assertEqual(res4["reason"], f"DUPLICATE_KEY:{fake_sig['key']}")

    def test_pre_entry_sl_invalidation_and_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            st_path = os.path.join(td, "cloud_paper_state.json")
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
                "tp1": 3795.0,
                "tp2": 3805.0,
                "sl_dist": 10.0,
                "be_moved": False,
                "wait_bars": 0,
                "held_bars": 0,
                "signal_bar_time": t0,
                "last_bar_checked": t0,
                "created_utc": "2026-12-08T16:00:00Z",
            }
            # Next bar collapses straight through SL 3770 -> INVALIDATED at 0.0R
            m5 = _m5_bars([(t0 + 300, 3782.0, 3782.0, 3768.0, 3769.0)])
            ev = csp.step_active_trade(state, m5, send_alerts=False)
            self.assertEqual(ev, ["INVALIDATED:TEST_INV"])
            self.assertIsNone(state["active_trade"])
            self.assertEqual(state["closed_trades"][0]["outcome"], "INVALIDATED")
            self.assertEqual(state["closed_trades"][0]["net_r"], 0.0)


if __name__ == "__main__":
    unittest.main()
