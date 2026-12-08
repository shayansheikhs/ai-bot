"""
research/replay_cache_guard.py - Strict SHA-256 & Fingerprint Integrity Guard for Track A Replay Cache.

Validates:
  - SHA-256 of historical CSV datasets (`RECENT_40D` and `HISTORICAL_18M`)
  - Strategy version (`cfg.STRATEGY_VERSION`)
  - Source-code SHA-256 fingerprints across core decision/risk/strategy modules
  - Configuration fingerprint (`forward_test.compute_config_fingerprint()`)
  - Modeled replay assumptions (spreads, slippage, commission, fill rule, calendar mode)
  - Dataset bounds (`start_utc`, `end_utc`, `bar_count`)

Any missing, mismatched, or stale cache fails closed cleanly and is invalidated.
"""

import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import forward_test
import gold_config as cfg
import production_policy as pp

TRACKED_SOURCE_FILES = (
    "production_policy.py",
    "gold_config.py",
    "gold_coordinator.py",
    "agent_1_session_news.py",
    "agent_2_usd_gate.py",
    "agent_3_smc_structure.py",
    "agent_4_quant_risk.py",
    "agent_ict_strategy.py",
    "agent_liquidity.py",
    "agent_flow.py",
    "agent_correlation.py",
    "agent_inspector.py",
    "agent_sniper.py",
    "agent_scalper.py",
    "advanced_desk_engine.py",
    "indicators.py",
    "lessons_guard.py",
    "orderflow.py",
    "research_filters.py",
    "smc_extras.py",
    "time_utils.py",
    "strategy_registry.py",
    "strategy_families.py",
    "replay_backtest.py",
    "research/track_a_forensic_audit.py",
    "research/full_production_bot_backtest.py",
    "research/replay_cache_guard.py",
    "research/backtest_live_scanner.py",
    "research/hf_strategy_lab.py",
    "research/monte_carlo_wf.py",
    "research/multi_strategy_research_suite.py",
    "research/production_config_comparison.py",
)

REPLAY_ASSUMPTIONS = {
    "spread_active_usd": 0.30,
    "spread_asian_usd": 0.60,
    "slippage_usd": 0.15,
    "commission_usd": 0.07,
    "fill_rule": "SL_BEFORE_TP_CAUSAL",
    "calendar_mode": "OFFLINE_EMPTY_PLACEHOLDER_UNVERIFIED",
    "enforce_strategy_selector": True,
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def build_cache_manifest(datasets_meta=None):
    """Build current cryptographic & configuration manifest for Track A replay cache."""
    csv_40 = os.path.join(ROOT, "data", "xauusd-m5-recent-40d.csv")
    csv_18 = os.path.join(ROOT, "data", "xauusd-m5-bid-2025-05-01-2026-11-16.csv")
    dataset_hashes = {}
    for label, p in (("recent_40d", csv_40), ("historical_18m", csv_18)):
        if os.path.exists(p):
            dataset_hashes[label] = sha256_file(p)

    src_hashes = {}
    for rel in TRACKED_SOURCE_FILES:
        fp = os.path.join(ROOT, rel)
        if not os.path.exists(fp):
            raise FileNotFoundError(f"Tracked replay dependency missing: {rel}")
        src_hashes[rel] = sha256_file(fp)

    bounds = {}
    if isinstance(datasets_meta, dict):
        for k in ("recent_40d", "historical_18m"):
            dm = (datasets_meta.get(k) or {}).get("meta") or datasets_meta.get(k) or {}
            bounds[k] = {
                "start_utc": dm.get("start_utc"),
                "end_utc": dm.get("end_utc"),
                "bar_count": dm.get("total_m5_bars"),
            }

    return {
        "schema_version": 2,
        "dataset_sha256": dataset_hashes,
        "strategy_version": str(getattr(cfg, "STRATEGY_VERSION", "v4.1")),
        "strategy_version_frozen": bool(getattr(cfg, "STRATEGY_VERSION_FROZEN", True)),
        "production_config": pp.get_production_config(),
        "source_code_fingerprints": src_hashes,
        "config_fingerprint": forward_test.compute_config_fingerprint(),
        "replay_assumptions": dict(REPLAY_ASSUMPTIONS),
        "dataset_bounds": bounds,
    }


def validate_replay_cache(cache_data, invalidate_path=None):
    """
    Strictly verify `cache_data['cache_manifest']` against current live datasets, source code, and config.
    If invalid/stale and `invalidate_path` is supplied, renames or removes stale cache and raises ValueError.
    """
    def _fail(msg):
        if invalidate_path and os.path.exists(invalidate_path):
            stale = invalidate_path + ".stale"
            try:
                if os.path.exists(stale):
                    os.remove(stale)
                os.replace(invalidate_path, stale)
            except Exception:
                pass
        raise ValueError(f"Replay cache integrity failure ({msg}) — invalidated. Run with --clean-cache to regenerate.")

    if not isinstance(cache_data, dict):
        _fail("cache root is not a JSON dict")
    manifest = cache_data.get("cache_manifest")
    if not isinstance(manifest, dict):
        _fail("missing cache_manifest")

    expected = build_cache_manifest({
        "recent_40d": cache_data.get("recent_40d") or {},
        "historical_18m": cache_data.get("historical_18m") or {},
    })

    for key in (
        "schema_version",
        "dataset_sha256",
        "strategy_version",
        "strategy_version_frozen",
        "production_config",
        "source_code_fingerprints",
        "config_fingerprint",
        "replay_assumptions",
    ):
        if manifest.get(key) != expected.get(key):
            _fail(f"mismatch on {key}")

    bounds = manifest.get("dataset_bounds") or {}
    for ds_k in ("recent_40d", "historical_18m"):
        b = bounds.get(ds_k) or {}
        if not b.get("start_utc") or not b.get("end_utc") or not b.get("bar_count"):
            _fail(f"missing dataset_bounds for {ds_k}")
        if b != expected["dataset_bounds"].get(ds_k):
            _fail(f"dataset_bounds mismatch for {ds_k}")

    return {"valid": True, "manifest": manifest}
