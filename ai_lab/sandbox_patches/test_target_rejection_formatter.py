"""Tests for sandbox target_rejection_formatter.py (isolating SCALPER_ONLY vs Track A attribution)."""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from target_rejection_formatter import format_wait_attribution


def test_scalper_only_does_not_overwrite_with_track_a_h4_block():
    res = format_wait_attribution(
        production_config="SCALPER_ONLY",
        scalper_reason="WAITING FOR CONFIRMATION",
        track_a_reason="BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 181)",
    )
    assert res["primary_strategy"] == "S1_M5_DISP_ACTIVE"
    assert "200+ candles" not in res["rejection_reason"]
    assert res["track_a_diagnostic"] == "BLOCKED: 4H trend ke liye 200+ candles chahiye (mile 181)"
