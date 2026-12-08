"""
Reproducible Experiment Registry (`ai_lab/experiment_registry.py`).
Tracks every tested strategy/parameter/dataset configuration in SQLite `ai_memory.db` table
`experiment_registry` AND exports `ai_lab/logs/experiment_registry.json`, preventing undocumented
repeated optimization against previously inspected unseen holdout slices.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from paths import AI_MEMORY_DB, LOGS_DIR, ensure_ai_lab_dirs


class ExperimentRegistry:
    def __init__(self, db_path: str | Path | None = None):
        ensure_ai_lab_dirs()
        self.db_path = str(db_path or AI_MEMORY_DB)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS experiment_registry (
                    exp_id TEXT PRIMARY KEY,
                    created_utc TEXT NOT NULL,
                    strategy_name TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    datasets_accessed_json TEXT NOT NULL,
                    holdout_touched INTEGER NOT NULL DEFAULT 0,
                    is_pf REAL,
                    is_n INTEGER,
                    oos1_pf REAL,
                    oos2_pf REAL,
                    holdout_pf REAL,
                    prospective_n INTEGER,
                    verdict TEXT NOT NULL,
                    rationale TEXT NOT NULL
                );
                """
            )
            conn.commit()

    def register_experiment(
        self,
        *,
        exp_id: str,
        strategy_name: str,
        params: dict,
        datasets_accessed: list[str],
        holdout_touched: bool,
        is_pf: float | None,
        is_n: int,
        oos1_pf: float | None,
        oos2_pf: float | None,
        holdout_pf: float | None,
        prospective_n: int = 0,
        verdict: str,
        rationale: str,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO experiment_registry (
                    exp_id, created_utc, strategy_name, params_json, datasets_accessed_json,
                    holdout_touched, is_pf, is_n, oos1_pf, oos2_pf, holdout_pf,
                    prospective_n, verdict, rationale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(exp_id) DO UPDATE SET
                    created_utc=excluded.created_utc,
                    params_json=excluded.params_json,
                    datasets_accessed_json=excluded.datasets_accessed_json,
                    holdout_touched=excluded.holdout_touched,
                    is_pf=excluded.is_pf,
                    is_n=excluded.is_n,
                    oos1_pf=excluded.oos1_pf,
                    oos2_pf=excluded.oos2_pf,
                    holdout_pf=excluded.holdout_pf,
                    prospective_n=excluded.prospective_n,
                    verdict=excluded.verdict,
                    rationale=excluded.rationale
                """,
                (
                    exp_id,
                    now_iso,
                    strategy_name,
                    json.dumps(params, sort_keys=True),
                    json.dumps(list(datasets_accessed)),
                    1 if holdout_touched else 0,
                    is_pf,
                    int(is_n),
                    oos1_pf,
                    oos2_pf,
                    holdout_pf,
                    int(prospective_n),
                    verdict,
                    rationale,
                ),
            )
            conn.commit()

    def list_experiments(self, limit: int = 100) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM experiment_registry ORDER BY created_utc DESC, exp_id ASC LIMIT ?",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["params"] = json.loads(d.pop("params_json"))
            d["datasets_accessed"] = json.loads(d.pop("datasets_accessed_json"))
            d["holdout_touched"] = bool(d["holdout_touched"])
            out.append(d)
        return out

    def count_holdout_touches(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) FROM experiment_registry WHERE holdout_touched = 1").fetchone()
            return int(row[0] or 0)

    def export_json(self, out_path: Path | None = None) -> Path:
        p = out_path or (LOGS_DIR / "experiment_registry.json")
        rows = self.list_experiments(limit=200)
        doc = {
            "exported_utc": datetime.now(timezone.utc).isoformat(),
            "total_experiments": len(rows),
            "holdout_touches_logged": self.count_holdout_touches(),
            "experiments": rows,
        }
        p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        return p
