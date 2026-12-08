"""Unit tests for Agent 10: High-Frequency Intraday Scalper (S1_M5_DISP_ACTIVE)."""
import unittest
from datetime import datetime, timezone

import agent_scalper


class _MockSource:
    symbol = "XAUUSD-TEST"
    is_demo = True

    def __init__(self, m5, m15, tick, h1=None, h4=None):
        self._m5 = m5
        self._m15 = m15
        self._tick = tick
        self._h1 = h1 or {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}
        self._h4 = h4 or {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}

    def get_tick(self):
        return self._tick

    def get_rates(self, tf, n):
        if tf == "M5":
            return {k: v[-n:] for k, v in self._m5.items()}
        if tf == "M15":
            return {k: v[-n:] for k, v in self._m15.items()}
        if tf == "H1":
            return {k: v[-n:] for k, v in self._h1.items()}
        if tf == "H4":
            return {k: v[-n:] for k, v in self._h4.items()}
        return {}


def _flat_m15(vol_last=600.0):
    t0 = 1796000000
    return {
        "time": [t0 + i * 900 for i in range(25)],
        "open": [3600.0] * 25,
        "high": [3602.0] * 25,
        "low": [3598.0] * 25,
        "close": [3600.0] * 25,
        "vol": [500.0] * 24 + [vol_last],
    }


class TestAgentScalper(unittest.TestCase):
    def test_flat_market_returns_none(self):
        t0 = 1796000000
        m5 = {
            "time": [t0 + i * 300 for i in range(12)],
            "open": [3600.0] * 12,
            "high": [3601.0] * 12,
            "low": [3599.0] * 12,
            "close": [3600.0] * 12,
            "vol": [100.0] * 12,
        }
        src = _MockSource(m5, _flat_m15(500.0), {"bid": 3600.0, "ask": 3600.3})
        res = agent_scalper.evaluate_scalper_signal(src, trend_1h="BEAR", trend_4h="BEAR", atr_1h=15.0, ignore_time=True)
        self.assertIsNone(res)

    def test_bearish_displacement_generates_valid_sell_plan(self):
        t0 = 1796000000
        # 11 tight candles around 3610-3608, then last candle drops from 3609 to 3598 (breaks low 3607, swing high 3611)
        m5 = {
            "time": [t0 + i * 300 for i in range(12)],
            "open": [3610.0] * 11 + [3609.0],
            "high": [3611.0] * 11 + [3609.5],
            "low": [3607.0] * 11 + [3597.5],
            "close": [3609.0] * 11 + [3598.0],
            "vol": [100.0] * 12,
        }
        # Entry expected: 3598 + 0.40*(3609.5 - 3598) = 3602.60; SL = 3611 + 1.50 = 3612.50 (dist = 9.90, within 0.6*15=9.0 .. 1.65*15=24.75)
        src = _MockSource(m5, _flat_m15(600.0), {"bid": 3602.4, "ask": 3602.7})
        res = agent_scalper.evaluate_scalper_signal(src, trend_1h="BEAR", trend_4h="BEAR", atr_1h=15.0, ignore_time=True)
        self.assertIsNotNone(res)
        self.assertTrue(res["approved"])
        self.assertEqual(res["side"], "SELL")
        self.assertEqual(res["grade"], "V4_SCALPER")
        self.assertEqual(res["lot"], 0.01)
        self.assertAlmostEqual(res["entry"], 3602.60, places=2)
        self.assertAlmostEqual(res["sl"], 3612.50, places=2)
        self.assertGreater(res["sl"], res["entry"])
        self.assertAlmostEqual(res["tp1"], round(3602.60 - 1.5 * 9.90, 2), places=2)

    def test_bullish_displacement_generates_valid_buy_plan(self):
        t0 = 1796000000
        m5 = {
            "time": [t0 + i * 300 for i in range(12)],
            "open": [3600.0] * 11 + [3601.0],
            "high": [3603.0] * 11 + [3612.5],
            "low": [3599.0] * 11 + [3600.5],
            "close": [3601.0] * 11 + [3612.0],
            "vol": [100.0] * 12,
        }
        # Entry expected: 3612.0 - 0.40*(3612.0 - 3600.5) = 3607.40; SL = 3599.0 - 1.50 = 3597.50 (dist = 9.90)
        src = _MockSource(m5, _flat_m15(600.0), {"bid": 3607.1, "ask": 3607.4})
        res = agent_scalper.evaluate_scalper_signal(src, trend_1h="BULL", trend_4h="NEUTRAL", atr_1h=15.0, ignore_time=True)
        self.assertIsNotNone(res)
        self.assertEqual(res["side"], "BUY")
        self.assertAlmostEqual(res["entry"], 3607.40, places=2)
        self.assertAlmostEqual(res["sl"], 3597.50, places=2)
        self.assertLess(res["sl"], res["entry"])
        self.assertAlmostEqual(res["tp1"], round(3607.40 + 1.5 * 9.90, 2), places=2)

    def test_chased_tick_is_rejected(self):
        t0 = 1796000000
        m5 = {
            "time": [t0 + i * 300 for i in range(12)],
            "open": [3610.0] * 11 + [3609.0],
            "high": [3611.0] * 11 + [3609.5],
            "low": [3607.0] * 11 + [3597.5],
            "close": [3609.0] * 11 + [3598.0],
            "vol": [100.0] * 12,
        }
        # Already ran far past entry (3602.60 - 0.75*9.90 = 3595.18)
        src = _MockSource(m5, _flat_m15(600.0), {"bid": 3593.0, "ask": 3593.3})
        res = agent_scalper.evaluate_scalper_signal(src, trend_1h="BEAR", trend_4h="BEAR", atr_1h=15.0, ignore_time=True)
        self.assertIsNone(res)

    def test_rollover_guard_blocks_during_ny_rollover(self):
        # Verify agent_scalper respects rollover session when ignore_time=False is tested indirectly via session check
        roll_dt = datetime(2026, 12, 1, 22, 10, tzinfo=timezone.utc)  # 17:10 NY
        sess = agent_scalper.check_session(roll_dt)
        self.assertTrue(sess["blocked"])


if __name__ == "__main__":
    unittest.main()
