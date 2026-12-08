"""
Portable project-relative path resolution for AI Lab (`ai_lab/`) and baseline (`gold-fix/`).
Replaces any hardcoded user-directory paths so the suite runs cleanly on any machine.
"""
from __future__ import annotations

import os
from pathlib import Path

AI_LAB_DIR: Path = Path(__file__).resolve().parent
PROJECT_ROOT: Path = AI_LAB_DIR.parent
GOLD_FIX_DIR: Path = PROJECT_ROOT / "gold-fix"

LOGS_DIR: Path = AI_LAB_DIR / "logs"
WEB_DIR: Path = AI_LAB_DIR / "web"
SANDBOX_PATCHES_DIR: Path = AI_LAB_DIR / "sandbox_patches"

AI_MEMORY_DB: Path = LOGS_DIR.parent / "ai_memory.db"
TOOL_EXEC_LOG_JSONL: Path = LOGS_DIR / "ai_tool_execution_logs.jsonl"
SHADOW_CACHE_JSON: Path = LOGS_DIR / "shadow_biquote_cache.json"
SHADOW_TEMP_DB: Path = LOGS_DIR / "shadow_biquote_temp.db"

GOLD_FIX_DATA_DIR: Path = GOLD_FIX_DIR / "data"
GOLD_DESK_DB: Path = GOLD_FIX_DIR / "gold_desk.db"
FORWARD_TEST_STATE_JSON: Path = GOLD_FIX_DIR / "logs" / "forward_tests" / "forward_test_state.json"
FORWARD_TEST_REPORT_MD: Path = GOLD_FIX_DIR / "BIQUOTE_4H_FORWARD_TEST_REPORT.md"

CSV_18M: Path = GOLD_FIX_DATA_DIR / "xauusd-m5-bid-2025-05-01-2026-11-16.csv"
CSV_40D: Path = GOLD_FIX_DATA_DIR / "xauusd-m5-recent-40d.csv"
CSV_BIQUOTE_M1: Path = GOLD_FIX_DATA_DIR / "biquote_archive" / "xauusd_m1.csv"


def ensure_ai_lab_dirs() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    SANDBOX_PATCHES_DIR.mkdir(parents=True, exist_ok=True)
    os.makedirs(str(LOGS_DIR), exist_ok=True)


def is_within_sandbox_patches(target_path: str | Path) -> bool:
    """Strictly verify target_path resolves inside ai_lab/sandbox_patches/ (prevents path traversal)."""
    try:
        resolved = Path(target_path).resolve()
        sandbox_root = SANDBOX_PATCHES_DIR.resolve()
        resolved.relative_to(sandbox_root)
        return True
    except Exception:
        return False
