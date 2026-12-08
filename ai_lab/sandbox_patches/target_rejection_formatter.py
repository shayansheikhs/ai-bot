"""
Sandbox Target File (PATCHED by sandbox_patcher agent):
Keeps S1_M5_DISP_ACTIVE WAIT attribution decoupled from Track A diagnostics under SCALPER_ONLY.
"""
from __future__ import annotations


def format_wait_attribution(
    *,
    production_config: str,
    scalper_reason: str | None,
    track_a_reason: str | None,
) -> dict:
    """FIXED VERSION: preserve strategy-specific diagnostics without overwriting S1_M5_DISP_ACTIVE."""
    is_scalper = str(production_config).strip().upper() == "SCALPER_ONLY"
    reason = scalper_reason or "WAITING FOR CONFIRMATION"
    if not is_scalper and reason == "WAITING FOR CONFIRMATION" and track_a_reason:
        reason = str(track_a_reason)
    return {
        "production_config": production_config,
        "primary_strategy": "S1_M5_DISP_ACTIVE" if is_scalper else "TRACK_A",
        "rejection_reason": reason,
        "track_a_diagnostic": track_a_reason,
    }
