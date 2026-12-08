"""
Durable SQLite Memory Store for Autonomous AI Lab (ai_lab/ai_memory.db).
NEVER deletes ai_memory.db on startup. Supports schema migration, persistent task queues,
restart recovery, tool execution audit logs, upcoming setups, losing trade root-cause
investigations, shadow paper trades, sandbox patch proposals, QA verdicts, and model benchmarks.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from paths import AI_MEMORY_DB, ensure_ai_lab_dirs


class MemoryStore:
    def __init__(self, db_path: str | Path | None = None):
        ensure_ai_lab_dirs()
        self.db_path = str(db_path or AI_MEMORY_DB)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS shadow_validations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        run_mode TEXT NOT NULL,
                        strategy_id TEXT NOT NULL,
                        side TEXT,
                        symbol TEXT NOT NULL,
                        entry_price REAL,
                        sl_price REAL,
                        tp_price REAL,
                        baseline_signal INTEGER NOT NULL,
                        shadow_action TEXT NOT NULL,
                        engine_mode TEXT NOT NULL,
                        role_scores_json TEXT NOT NULL,
                        devils_advocate_json TEXT NOT NULL,
                        qa_verdict TEXT NOT NULL,
                        reason TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS incident_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        incident_code TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        component TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        root_cause TEXT NOT NULL,
                        proposal_json TEXT NOT NULL,
                        verified_safe INTEGER NOT NULL,
                        resolution_status TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS qa_verdicts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        validation_id INTEGER NOT NULL,
                        verdict TEXT NOT NULL,
                        min_rr_ok INTEGER NOT NULL,
                        invariant_ok INTEGER NOT NULL,
                        notes TEXT NOT NULL,
                        FOREIGN KEY(validation_id) REFERENCES shadow_validations(id)
                    );

                    CREATE TABLE IF NOT EXISTS task_queue (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        updated_utc TEXT NOT NULL,
                        task_type TEXT NOT NULL,
                        assigned_agent TEXT NOT NULL,
                        status TEXT NOT NULL,
                        priority INTEGER NOT NULL DEFAULT 5,
                        payload_json TEXT NOT NULL,
                        result_json TEXT,
                        retries INTEGER NOT NULL DEFAULT 0,
                        max_retries INTEGER NOT NULL DEFAULT 2,
                        budget_sec REAL NOT NULL DEFAULT 60.0,
                        error TEXT
                    );

                    CREATE TABLE IF NOT EXISTS tool_executions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        task_id INTEGER,
                        agent_name TEXT NOT NULL,
                        tool_name TEXT NOT NULL,
                        args_json TEXT NOT NULL,
                        allowed INTEGER NOT NULL,
                        validation_error TEXT,
                        output_json TEXT,
                        latency_ms REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS agent_findings (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        task_id INTEGER,
                        agent_name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        evidence_json TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS upcoming_setups (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        expires_utc TEXT NOT NULL,
                        side TEXT NOT NULL,
                        strategy_id TEXT NOT NULL,
                        readiness_score REAL NOT NULL,
                        status TEXT NOT NULL,
                        trigger_price REAL,
                        sl_preview REAL,
                        tp_preview REAL,
                        analysis_json TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS losing_trade_investigations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        trade_ref TEXT NOT NULL,
                        strategy_id TEXT NOT NULL,
                        side TEXT NOT NULL,
                        net_r REAL NOT NULL,
                        classification TEXT NOT NULL,
                        root_cause TEXT NOT NULL,
                        telemetry_json TEXT NOT NULL,
                        hypothesis_json TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS shadow_paper_trades (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        closed_utc TEXT,
                        track TEXT NOT NULL,
                        strategy_id TEXT NOT NULL,
                        side TEXT NOT NULL,
                        entry REAL NOT NULL,
                        sl REAL NOT NULL,
                        tp REAL NOT NULL,
                        status TEXT NOT NULL,
                        fill_price REAL,
                        exit_price REAL,
                        net_r REAL,
                        spread_usd REAL,
                        latency_ms REAL,
                        meta_json TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS patch_proposals (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        task_id INTEGER,
                        author_agent TEXT NOT NULL,
                        target_path TEXT NOT NULL,
                        diff_summary TEXT NOT NULL,
                        test_result TEXT NOT NULL,
                        qa_status TEXT NOT NULL,
                        qa_notes TEXT NOT NULL,
                        requires_human_approval INTEGER NOT NULL DEFAULT 1
                    );

                    CREATE TABLE IF NOT EXISTS model_benchmarks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        model_name TEXT NOT NULL,
                        prompt_tok_s REAL NOT NULL,
                        gen_tok_s REAL NOT NULL,
                        latency_ms REAL NOT NULL,
                        ram_delta_mb REAL NOT NULL,
                        json_pass_rate REAL NOT NULL,
                        tool_call_ok INTEGER NOT NULL,
                        scanner_impact_ms REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS improvement_workflows (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        trigger_code TEXT NOT NULL,
                        stage_detect_json TEXT NOT NULL,
                        stage_investigate_json TEXT NOT NULL,
                        stage_research_json TEXT NOT NULL,
                        stage_hypothesis_json TEXT NOT NULL,
                        stage_experiment_json TEXT NOT NULL,
                        stage_qa_json TEXT NOT NULL,
                        recommendation_json TEXT NOT NULL,
                        requires_human_approval INTEGER NOT NULL DEFAULT 1
                    );

                    CREATE TABLE IF NOT EXISTS latency_telemetry (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_utc TEXT NOT NULL,
                        bar_time_utc TEXT,
                        side TEXT,
                        obs_to_setup_ms REAL NOT NULL,
                        ai_lookup_ms REAL NOT NULL,
                        det_confirm_ms REAL NOT NULL,
                        order_create_ms REAL NOT NULL,
                        e2e_total_ms REAL NOT NULL,
                        missed_due_to_delay INTEGER NOT NULL DEFAULT 0,
                        notes TEXT NOT NULL
                    );
                    """
                )
                # Idempotent column migrations on durable existing tables
                existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(shadow_paper_trades)").fetchall()}
                for col, col_def in (
                    ("signal_key", "TEXT"),
                    ("filled_utc", "TEXT"),
                    ("cooldown_until_utc", "TEXT"),
                ):
                    if col not in existing_cols:
                        conn.execute(f"ALTER TABLE shadow_paper_trades ADD COLUMN {col} {col_def}")
                conn.commit()
            finally:
                conn.close()

    # ---------- Validations & QA ----------
    def record_validation(
        self,
        *,
        run_mode: str,
        strategy_id: str,
        side: str | None,
        symbol: str,
        entry_price: float | None,
        sl_price: float | None,
        tp_price: float | None,
        baseline_signal: bool,
        shadow_action: str,
        engine_mode: str,
        role_scores: dict,
        devils_advocate: dict,
        qa_verdict: str,
        reason: str,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO shadow_validations (
                        created_utc, run_mode, strategy_id, side, symbol,
                        entry_price, sl_price, tp_price, baseline_signal,
                        shadow_action, engine_mode, role_scores_json,
                        devils_advocate_json, qa_verdict, reason
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now, run_mode, strategy_id, side, symbol,
                        entry_price, sl_price, tp_price, 1 if baseline_signal else 0,
                        shadow_action, engine_mode, json.dumps(role_scores),
                        json.dumps(devils_advocate), qa_verdict, reason,
                    ),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def record_qa_verdict(
        self,
        *,
        validation_id: int,
        verdict: str,
        min_rr_ok: bool,
        invariant_ok: bool,
        notes: str,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT INTO qa_verdicts (created_utc, validation_id, verdict, min_rr_ok, invariant_ok, notes) VALUES (?, ?, ?, ?, ?, ?)",
                    (now, validation_id, verdict, 1 if min_rr_ok else 0, 1 if invariant_ok else 0, notes),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    # ---------- Incidents ----------
    def record_incident(
        self,
        *,
        incident_code: str,
        severity: str,
        component: str,
        summary: str,
        root_cause: str,
        proposal: dict,
        verified_safe: bool,
        resolution_status: str = "PROPOSED_NON_DESTRUCTIVE",
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO incident_logs (
                        created_utc, incident_code, severity, component,
                        summary, root_cause, proposal_json, verified_safe, resolution_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, incident_code, severity, component, summary, root_cause, json.dumps(proposal), 1 if verified_safe else 0, resolution_status),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    # ---------- Persistent Task Queue ----------
    def enqueue_task(
        self,
        *,
        task_type: str,
        assigned_agent: str,
        payload: dict,
        priority: int = 5,
        max_retries: int = 2,
        budget_sec: float = 60.0,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO task_queue (
                        created_utc, updated_utc, task_type, assigned_agent, status,
                        priority, payload_json, retries, max_retries, budget_sec
                    ) VALUES (?, ?, ?, ?, 'PENDING', ?, ?, 0, ?, ?)
                    """,
                    (now, now, task_type, assigned_agent, int(priority), json.dumps(payload), int(max_retries), float(budget_sec)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def claim_next_task(self) -> dict | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM task_queue WHERE status IN ('PENDING', 'RETRYING') ORDER BY priority ASC, id ASC LIMIT 1"
                ).fetchone()
                if not row:
                    return None
                conn.execute(
                    "UPDATE task_queue SET status = 'IN_PROGRESS', updated_utc = ? WHERE id = ?",
                    (now, int(row["id"])),
                )
                conn.commit()
                d = dict(row)
                d["status"] = "IN_PROGRESS"
                return d
            finally:
                conn.close()

    def complete_task(self, task_id: int, result: dict) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE task_queue SET status = 'DONE', updated_utc = ?, result_json = ? WHERE id = ?",
                    (now, json.dumps(result, default=str), int(task_id)),
                )
                conn.commit()
            finally:
                conn.close()

    def fail_task(self, task_id: int, error: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT retries, max_retries FROM task_queue WHERE id = ?", (int(task_id),)).fetchone()
                if not row:
                    return "FAILED"
                retries = int(row["retries"]) + 1
                new_status = "RETRYING" if retries <= int(row["max_retries"]) else "FAILED"
                conn.execute(
                    "UPDATE task_queue SET status = ?, retries = ?, updated_utc = ?, error = ? WHERE id = ?",
                    (new_status, retries, now, error[:1000], int(task_id)),
                )
                conn.commit()
                return new_status
            finally:
                conn.close()

    def recover_interrupted_tasks(self) -> int:
        """Reset IN_PROGRESS tasks left behind by an abrupt restart back to RETRYING or FAILED."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT id, retries, max_retries FROM task_queue WHERE status = 'IN_PROGRESS'").fetchall()
                recovered = 0
                for r in rows:
                    next_ret = int(r["retries"]) + 1
                    st = "RETRYING" if next_ret <= int(r["max_retries"]) else "FAILED"
                    conn.execute(
                        "UPDATE task_queue SET status = ?, retries = ?, updated_utc = ?, error = ? WHERE id = ?",
                        (st, next_ret, now, "Recovered from interrupted IN_PROGRESS state", int(r["id"])),
                    )
                    recovered += 1
                conn.commit()
                return recovered
            finally:
                conn.close()

    # ---------- Tool Execution, Findings, Setups, SL Investigations, Patches ----------
    def record_tool_execution(
        self,
        *,
        task_id: int | None,
        agent_name: str,
        tool_name: str,
        args: dict,
        allowed: bool,
        validation_error: str | None,
        output: dict | None,
        latency_ms: float,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO tool_executions (
                        created_utc, task_id, agent_name, tool_name, args_json,
                        allowed, validation_error, output_json, latency_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now, task_id, agent_name, tool_name, json.dumps(args, default=str),
                        1 if allowed else 0, validation_error,
                        json.dumps(output, default=str) if output is not None else None,
                        float(latency_ms),
                    ),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def record_finding(
        self,
        *,
        task_id: int | None,
        agent_name: str,
        category: str,
        severity: str,
        summary: str,
        evidence: dict,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT INTO agent_findings (created_utc, task_id, agent_name, category, severity, summary, evidence_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (now, task_id, agent_name, category, severity, summary, json.dumps(evidence, default=str)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def upsert_upcoming_setup(
        self,
        *,
        expires_utc: str,
        side: str,
        strategy_id: str,
        readiness_score: float,
        status: str,
        trigger_price: float | None,
        sl_preview: float | None,
        tp_preview: float | None,
        analysis: dict,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO upcoming_setups (
                        created_utc, expires_utc, side, strategy_id, readiness_score,
                        status, trigger_price, sl_preview, tp_preview, analysis_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, expires_utc, side, strategy_id, float(readiness_score), status, trigger_price, sl_preview, tp_preview, json.dumps(analysis, default=str)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def invalidate_expired_setups(self, now_utc: str | None = None) -> int:
        now = now_utc or datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "UPDATE upcoming_setups SET status = 'EXPIRED' WHERE status = 'WATCHING' AND expires_utc < ?",
                    (now,),
                )
                conn.commit()
                return int(cur.rowcount)
            finally:
                conn.close()

    def record_losing_trade_investigation(
        self,
        *,
        trade_ref: str,
        strategy_id: str,
        side: str,
        net_r: float,
        classification: str,
        root_cause: str,
        telemetry: dict,
        hypothesis: dict,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO losing_trade_investigations (
                        created_utc, trade_ref, strategy_id, side, net_r,
                        classification, root_cause, telemetry_json, hypothesis_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, trade_ref, strategy_id, side, float(net_r), classification, root_cause, json.dumps(telemetry, default=str), json.dumps(hypothesis, default=str)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def record_patch_proposal(
        self,
        *,
        task_id: int | None,
        author_agent: str,
        target_path: str,
        diff_summary: str,
        test_result: str,
        qa_status: str,
        qa_notes: str,
        requires_human_approval: bool = True,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO patch_proposals (
                        created_utc, task_id, author_agent, target_path, diff_summary,
                        test_result, qa_status, qa_notes, requires_human_approval
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, task_id, author_agent, target_path, diff_summary, test_result, qa_status, qa_notes, 1 if requires_human_approval else 0),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def record_shadow_paper_trade(
        self,
        *,
        track: str,
        strategy_id: str,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        status: str,
        spread_usd: float,
        latency_ms: float,
        meta: dict,
        signal_key: str | None = None,
        fill_price: float | None = None,
        filled_utc: str | None = None,
        exit_price: float | None = None,
        net_r: float | None = None,
        closed_utc: str | None = None,
        created_utc: str | None = None,
    ) -> int:
        now = created_utc or datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO shadow_paper_trades (
                        created_utc, closed_utc, track, strategy_id, side, entry, sl, tp,
                        status, fill_price, exit_price, net_r, spread_usd, latency_ms, meta_json,
                        signal_key, filled_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, closed_utc, track, strategy_id, side, float(entry), float(sl), float(tp), status, fill_price, exit_price, net_r, float(spread_usd), float(latency_ms), json.dumps(meta, default=str), signal_key, filled_utc),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def update_shadow_paper_trade(self, trade_id: int, *, status: str, fill_price: float | None = None, filled_utc: str | None = None, exit_price: float | None = None, net_r: float | None = None, closed_utc: str | None = None, meta: dict | None = None) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE shadow_paper_trades
                    SET status = ?, fill_price = COALESCE(?, fill_price),
                        filled_utc = COALESCE(?, filled_utc),
                        exit_price = COALESCE(?, exit_price),
                        net_r = COALESCE(?, net_r),
                        closed_utc = COALESCE(?, closed_utc),
                        meta_json = COALESCE(?, meta_json)
                    WHERE id = ?
                    """,
                    (status, fill_price, filled_utc, exit_price, net_r, closed_utc, json.dumps(meta, default=str) if meta is not None else None, int(trade_id)),
                )
                conn.commit()
            finally:
                conn.close()

    def get_existing_signal_keys(self, track: str | None = None) -> set[str]:
        with self._lock:
            conn = self._connect()
            try:
                if track:
                    rows = conn.execute("SELECT signal_key FROM shadow_paper_trades WHERE track = ? AND signal_key IS NOT NULL", (track,)).fetchall()
                else:
                    rows = conn.execute("SELECT signal_key FROM shadow_paper_trades WHERE signal_key IS NOT NULL").fetchall()
                return {str(r[0]) for r in rows if r[0]}
            finally:
                conn.close()

    def record_latency_telemetry(
        self,
        *,
        bar_time_utc: str | None,
        side: str | None,
        obs_to_setup_ms: float,
        ai_lookup_ms: float,
        det_confirm_ms: float,
        order_create_ms: float,
        e2e_total_ms: float,
        missed_due_to_delay: bool,
        notes: str,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO latency_telemetry (
                        created_utc, bar_time_utc, side, obs_to_setup_ms, ai_lookup_ms,
                        det_confirm_ms, order_create_ms, e2e_total_ms, missed_due_to_delay, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, bar_time_utc, side, float(obs_to_setup_ms), float(ai_lookup_ms), float(det_confirm_ms), float(order_create_ms), float(e2e_total_ms), 1 if missed_due_to_delay else 0, notes),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def get_recent_latency(self, limit: int = 40) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM latency_telemetry ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def record_improvement_workflow(
        self,
        *,
        trigger_code: str,
        stage_detect: dict,
        stage_investigate: dict,
        stage_research: dict,
        stage_hypothesis: dict,
        stage_experiment: dict,
        stage_qa: dict,
        recommendation: dict,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO improvement_workflows (
                        created_utc, trigger_code, stage_detect_json, stage_investigate_json,
                        stage_research_json, stage_hypothesis_json, stage_experiment_json,
                        stage_qa_json, recommendation_json, requires_human_approval
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (now, trigger_code, json.dumps(stage_detect, default=str), json.dumps(stage_investigate, default=str), json.dumps(stage_research, default=str), json.dumps(stage_hypothesis, default=str), json.dumps(stage_experiment, default=str), json.dumps(stage_qa, default=str), json.dumps(recommendation, default=str)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def get_improvement_workflows(self, limit: int = 20) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM improvement_workflows ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def record_model_benchmark(
        self,
        *,
        model_name: str,
        prompt_tok_s: float,
        gen_tok_s: float,
        latency_ms: float,
        ram_delta_mb: float,
        json_pass_rate: float,
        tool_call_ok: bool,
        scanner_impact_ms: float,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO model_benchmarks (
                        created_utc, model_name, prompt_tok_s, gen_tok_s, latency_ms,
                        ram_delta_mb, json_pass_rate, tool_call_ok, scanner_impact_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, model_name, float(prompt_tok_s), float(gen_tok_s), float(latency_ms), float(ram_delta_mb), float(json_pass_rate), 1 if tool_call_ok else 0, float(scanner_impact_ms)),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    # ---------- Queries & Dashboard Summaries ----------
    def get_recent_incidents(self, incident_code: str | None = None, limit: int = 20) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                if incident_code:
                    rows = conn.execute("SELECT * FROM incident_logs WHERE incident_code = ? ORDER BY id DESC LIMIT ?", (incident_code, int(limit))).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM incident_logs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_recent_validations(self, limit: int = 50) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM shadow_validations ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_tasks(self, limit: int = 40) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM task_queue ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_tools(self, limit: int = 50) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM tool_executions ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_findings(self, limit: int = 40) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM agent_findings ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_setups(self, limit: int = 20) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM upcoming_setups ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_sl_investigations(self, limit: int = 30) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM losing_trade_investigations ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_recent_patches(self, limit: int = 20) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                return [dict(r) for r in conn.execute("SELECT * FROM patch_proposals ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()

    def get_shadow_trades(self, track: str | None = None, limit: int = 100) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                if track:
                    rows = conn.execute("SELECT * FROM shadow_paper_trades WHERE track = ? ORDER BY id DESC LIMIT ?", (track, int(limit))).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM shadow_paper_trades ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_stats(self) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                return {
                    "validations_total": int(conn.execute("SELECT COUNT(*) FROM shadow_validations").fetchone()[0]),
                    "approved_shadow": int(conn.execute("SELECT COUNT(*) FROM shadow_validations WHERE shadow_action = 'APPROVED_SHADOW'").fetchone()[0]),
                    "vetoed_shadow": int(conn.execute("SELECT COUNT(*) FROM shadow_validations WHERE shadow_action = 'VETOED_SHADOW'").fetchone()[0]),
                    "incidents_logged": int(conn.execute("SELECT COUNT(*) FROM incident_logs").fetchone()[0]),
                    "qa_verdicts_total": int(conn.execute("SELECT COUNT(*) FROM qa_verdicts").fetchone()[0]),
                    "tasks_total": int(conn.execute("SELECT COUNT(*) FROM task_queue").fetchone()[0]),
                    "tasks_done": int(conn.execute("SELECT COUNT(*) FROM task_queue WHERE status = 'DONE'").fetchone()[0]),
                    "tool_executions_total": int(conn.execute("SELECT COUNT(*) FROM tool_executions").fetchone()[0]),
                    "findings_total": int(conn.execute("SELECT COUNT(*) FROM agent_findings").fetchone()[0]),
                    "upcoming_setups_total": int(conn.execute("SELECT COUNT(*) FROM upcoming_setups").fetchone()[0]),
                    "sl_investigations_total": int(conn.execute("SELECT COUNT(*) FROM losing_trade_investigations").fetchone()[0]),
                    "patch_proposals_total": int(conn.execute("SELECT COUNT(*) FROM patch_proposals").fetchone()[0]),
                    "shadow_paper_trades_total": int(conn.execute("SELECT COUNT(*) FROM shadow_paper_trades").fetchone()[0]),
                }
            finally:
                conn.close()
