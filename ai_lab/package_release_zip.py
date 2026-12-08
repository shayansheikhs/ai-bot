"""
Packages the sanitized Phase 3 final release ZIP excluding .env secrets (except .env.example),
caches, transient SQLite WAL/SHM/temp files, and any large binaries/GGUF weights,
and verifies zero secret leaks and presence of ALL 9 Phase 3 markdown deliverables + JSONL + tests + DB.
"""
from __future__ import annotations

import os
import zipfile

from paths import PROJECT_ROOT

ROOT_DIR = str(PROJECT_ROOT)
ZIP_PATH = os.path.join(ROOT_DIR, "Gold-Desk-Independent-UI-Audit-Patch-Validated.zip")

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".git", ".venv", "venv", "node_modules"}
EXCLUDE_EXTS = {".pyc", ".pyo", ".stale", ".tmp", ".db-wal", ".db-shm", ".gguf", ".exe", ".dll"}


def should_include(arc_rel: str, fname: str) -> bool:
    parts = set(arc_rel.replace("\\", "/").split("/"))
    if parts & EXCLUDE_DIRS:
        return False
    low = fname.lower()
    if low == ".env" or (low.startswith(".env.") and low != ".env.example"):
        return False
    if any(low.endswith(ext) for ext in EXCLUDE_EXTS):
        return False
    return True


def main():
    tmp_zip = ZIP_PATH + ".tmp"
    if os.path.exists(tmp_zip):
        os.remove(tmp_zip)

    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for top in ("gold-fix", "ai_lab"):
            top_abs = os.path.join(ROOT_DIR, top)
            for root, dirs, files in os.walk(top_abs):
                dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
                for fn in files:
                    abs_p = os.path.join(root, fn)
                    rel_p = os.path.relpath(abs_p, ROOT_DIR).replace("\\", "/")
                    if not should_include(rel_p, fn):
                        continue
                    try:
                        zf.write(abs_p, rel_p)
                    except PermissionError:
                        continue
        root_report = os.path.join(ROOT_DIR, "VALIDATION_AND_RELEASE_REPORT.md")
        if os.path.isfile(root_report):
            zf.write(root_report, "VALIDATION_AND_RELEASE_REPORT.md")

    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    os.replace(tmp_zip, ZIP_PATH)

    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        names = zf.namelist()
        env_leaks = [
            n
            for n in names
            if (os.path.basename(n).lower() == ".env" or os.path.basename(n).lower().startswith(".env."))
            and os.path.basename(n).lower() != ".env.example"
        ]
        required = [
            "ai_lab/MISSED_FOUR_MOVES_FORENSIC_REPORT.md",
            "ai_lab/EXPIRED_ENTRY_OPTIMIZATION_REPORT.md",
            "ai_lab/FORWARD_TEST_RELIABILITY_REPORT.md",
            "ai_lab/ADVANCED_AI_REASONING_BENCHMARK.md",
            "ai_lab/AUTONOMOUS_QUANT_RESEARCH_REPORT.md",
            "ai_lab/STRUCTURAL_CONTINUATION_STRATEGY_REPORT.md",
            "ai_lab/DAILY_10_SIGNAL_RESEARCH_V4.md",
            "ai_lab/PRE_SIGNAL_LATENCY_AND_COVERAGE_REPORT.md",
            "ai_lab/MULTI_TRACK_LIVE_PAPER_COMPARISON.md",
            "ai_lab/logs/ai_tool_execution_logs.jsonl",
            "ai_lab/test_ai_lab.py",
            "ai_lab/test_real_ai_integration.py",
            "ai_lab/ai_memory.db",
            "VALIDATION_AND_RELEASE_REPORT.md",
            "ai_lab/VALIDATION_AND_RELEASE_REPORT.md",
            "ai_lab/chrome_regression_test.py",
            "ai_lab/run_verified_parity_validation.py",
            "ai_lab/verify_live_sync_and_replay.py",
            "ai_lab/test_backtest_live_parity.py",
            "ai_lab/final_results/chrome_regression_report.json",
            "ai_lab/final_results/parity_validation_summary.json",
            "ai_lab/final_results/ablation_summary.json",
            "ai_lab/final_results/frequency_feasibility_summary.json",
            "ai_lab/final_results/timestamp_sync_audit.json",
            "ai_lab/final_results/biquote_prospective_parity_replay.json",
            "ai_lab/final_results/track_a_parity_trades.csv",
            "ai_lab/final_results/track_b_parity_trades.csv",
            "ai_lab/final_results/track_c_parity_trades.csv",
            "ai_lab/final_results/track_d_det_parity_trades.csv",
            "ai_lab/final_results/track_d_ai_live_decisions.csv",
            "ai_lab/final_results/missed_moves_and_timing_audit.csv",
            "ai_lab/final_results/live_signal_decisions.csv",
            "ai_lab/final_results/screenshots/01_main_smc_chart_1920.png",
            "ai_lab/final_results/screenshots/02_agents_diagnostics_1920.png",
            "ai_lab/final_results/screenshots/03_floor_studio_1920.png",
            "ai_lab/final_results/screenshots/04_floor_dark_1366.png",
            "ai_lab/final_results/screenshots/05_heatmap_15m_1920.png",
            "ai_lab/final_results/screenshots/06_heatmap_1366.png",
            "ai_lab/final_results/screenshots/07_settings_1920.png",
            "ai_lab/final_results/screenshots/08_ai_control_center_1920.png",
            "ai_lab/final_results/screenshots/09_responsive_1024.png",
        ]
        missing_req = [r for r in required if r not in names]
        print("ZIP_CREATED:", ZIP_PATH)
        print("ZIP_SIZE_MB:", round(os.path.getsize(ZIP_PATH) / (1024 * 1024), 2))
        print("TOTAL_ENTRIES:", len(names))
        print("ENV_ENTRIES:", len(env_leaks))
        print("MISSING_REQUIRED:", missing_req)
        assert len(env_leaks) == 0, f"Forbidden .env leaks: {env_leaks}"
        assert not missing_req, f"Missing required deliverables: {missing_req}"


if __name__ == "__main__":
    main()
