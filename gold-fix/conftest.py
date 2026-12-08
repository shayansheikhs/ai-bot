import pytest

import gold_config as cfg


@pytest.fixture(autouse=True)
def _diag_tmp_dir(tmp_path, monkeypatch):
    """Tests asli logs/ folder mein diagnostics na likhein."""
    monkeypatch.setattr(cfg, "SIGNAL_DIAG_DIR", str(tmp_path / "diag_logs"))


# v8.4: DemoSource "bull_setup" ka synthetic sweep Asian Low ko asli cross+reclaim nahi karta (sirf purane loose
# major check se pass hota tha). Pipeline-mechanics tests ke liye wahi loose check rakhte hain; strict check ke
# apne tests test_v83_sell_symmetry.py mein hain.
_LEGACY_MAJOR_TESTS = {
    "test_manual_order_uses_fresh_server_audit", "test_manual_order_lot_cap", "test_bull_setup_is_approved",
    "test_small_account_blocked_not_silently_capped", "test_offsession_adapted_tp",
    "test_pipeline_has_orderflow_and_still_signals", "test_bull_setup_still_produces_signal",
}


@pytest.fixture(autouse=True)
def _legacy_major_for_demo(request, monkeypatch):
    if request.node.originalname in _LEGACY_MAJOR_TESTS:
        monkeypatch.setattr(cfg, "MAJOR_SWEEP_STRICT", False)
