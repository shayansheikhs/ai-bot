"""
db_store.py - Thread-safe SQLite Persistence Layer for Gold Quant Desk (gold_desk.db)
Stores: candles, smc_objects, signals, signal_updates, scan_logs, rejected_setups, daily_stats.
Respects source.diag_disabled / custom db_path cleanly for unit tests & backtests.
"""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

import gold_config as cfg

HERE = os.path.dirname(os.path.abspath(__file__))
_lock = threading.RLock()
_init_paths = set()


def get_db_path(db_path=None):
    if db_path:
        return db_path
    return os.path.join(HERE, getattr(cfg, "DB_FILE", "gold_desk.db"))


def _connect(db_path=None):
    path = get_db_path(db_path)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with _lock:
        if path not in _init_paths:
            _init_schema(conn)
            _init_paths.add(path)
    return conn


def _init_schema(conn):
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS candles (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            time_utc INTEGER NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL DEFAULT 0,
            spread REAL,
            complete INTEGER DEFAULT 1,
            PRIMARY KEY (symbol, timeframe, time_utc)
        );
        CREATE TABLE IF NOT EXISTS smc_objects (
            obj_id TEXT PRIMARY KEY,
            timeframe TEXT NOT NULL,
            obj_type TEXT NOT NULL,
            direction TEXT,
            zone_high REAL,
            zone_low REAL,
            anchor_time INTEGER,
            confirmed_time INTEGER,
            status TEXT,
            touches INTEGER DEFAULT 0,
            meta_json TEXT
        );
        CREATE TABLE IF NOT EXISTS signals (
            signal_key TEXT PRIMARY KEY,
            ts_utc TEXT NOT NULL,
            symbol TEXT,
            side TEXT NOT NULL,
            strategy TEXT,
            score INTEGER,
            grade TEXT,
            entry REAL,
            sl REAL,
            tp1 REAL,
            tp2 REAL,
            tp3 REAL,
            lot REAL,
            units REAL,
            risk_usd REAL,
            expiry_ts INTEGER,
            status TEXT DEFAULT 'SIGNAL',
            r_realized REAL,
            meta_json TEXT
        );
        CREATE TABLE IF NOT EXISTS signal_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_key TEXT NOT NULL,
            ts_utc TEXT NOT NULL,
            event TEXT NOT NULL,
            price REAL,
            r_at_event REAL,
            note TEXT
        );
        CREATE TABLE IF NOT EXISTS scan_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            symbol TEXT,
            timeframe TEXT,
            regime TEXT,
            session_name TEXT,
            buy_state TEXT,
            sell_state TEXT,
            reason TEXT
        );
        CREATE TABLE IF NOT EXISTS rejected_setups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            side TEXT NOT NULL,
            strategy TEXT,
            score INTEGER,
            gate_failed TEXT,
            reasons_json TEXT
        );
        CREATE TABLE IF NOT EXISTS daily_stats (
            date_utc TEXT PRIMARY KEY,
            signals_count INTEGER DEFAULT 0,
            wins INTEGER DEFAULT 0,
            losses INTEGER DEFAULT 0,
            breakevens INTEGER DEFAULT 0,
            r_total REAL DEFAULT 0.0,
            pnl_usd REAL DEFAULT 0.0
        );
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_utc TEXT NOT NULL,
            description TEXT
        );
        CREATE TABLE IF NOT EXISTS health_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            component TEXT NOT NULL,
            status TEXT NOT NULL,
            latency_ms REAL,
            detail TEXT
        );
        CREATE TABLE IF NOT EXISTS connection_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            source_name TEXT,
            error_msg TEXT
        );
        CREATE TABLE IF NOT EXISTS backtest_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            strategy_version TEXT,
            dataset_name TEXT,
            n_trades INTEGER,
            win_rate REAL,
            profit_factor REAL,
            expectancy_r REAL,
            max_dd_r REAL,
            net_r REAL,
            report_json TEXT
        );
        CREATE TABLE IF NOT EXISTS forward_test_runs (
            run_id TEXT PRIMARY KEY,
            started_utc TEXT NOT NULL,
            ended_utc TEXT,
            source_class TEXT,
            duration_min INTEGER,
            signals_count INTEGER DEFAULT 0,
            trades_count INTEGER DEFAULT 0,
            unresolved_count INTEGER DEFAULT 0,
            net_r REAL DEFAULT 0.0,
            status TEXT,
            report_json TEXT
        );
        CREATE TABLE IF NOT EXISTS proposed_param_changes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_utc TEXT NOT NULL,
            strategy_id TEXT NOT NULL,
            version TEXT NOT NULL,
            diff_json TEXT,
            rationale TEXT,
            oos_metrics_json TEXT,
            auto_applied INTEGER DEFAULT 0,
            status TEXT DEFAULT 'PENDING_MANUAL_APPROVAL'
        );
        """
    )
    _apply_migrations_on_conn(conn)
    conn.commit()


def _apply_migrations_on_conn(conn):
    """Idempotent schema migration runner preserving all existing SQLite rows."""
    cur = conn.cursor()
    cur.execute("SELECT version FROM schema_migrations")
    applied = {int(r[0]) for r in cur.fetchall()}

    if 1 not in applied:
        cols = {r[1] for r in cur.execute("PRAGMA table_info(signals)").fetchall()}
        add_cols = [
            ("strategy_version", "TEXT DEFAULT 'v4.1'"),
            ("data_source", "TEXT"),
            ("source_class", "TEXT"),
            ("confirmation_stage", "TEXT"),
            ("mfe_r", "REAL"),
            ("mae_r", "REAL"),
            ("execution_assumptions", "TEXT"),
            ("record_env", "TEXT DEFAULT 'PAPER'"),
        ]
        for cname, ctype in add_cols:
            if cname not in cols:
                cur.execute(f"ALTER TABLE signals ADD COLUMN {cname} {ctype}")
        cur.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, applied_utc, description) VALUES (?, ?, ?)",
            (1, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "Add provenance, confirmation stage, MFE/MAE columns to signals"),
        )


def run_migrations(db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            _apply_migrations_on_conn(conn)
            conn.commit()
            rows = conn.execute("SELECT version, applied_utc, description FROM schema_migrations ORDER BY version").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def init_db(db_path=None):
    conn = _connect(db_path)
    conn.close()
    return get_db_path(db_path)


def save_candles(symbol, timeframe, bars, db_path=None):
    """Persist closed candles dict {time, open, high, low, close, vol, [spread]} into SQLite cache."""
    if not bars or not bars.get("time"):
        return 0
    times = bars["time"]
    opens, highs, lows, closes = bars["open"], bars["high"], bars["low"], bars["close"]
    vols = bars.get("vol") or [0.0] * len(times)
    spreads = bars.get("spread") or [None] * len(times)
    rows = [
        (symbol, timeframe, int(times[i]), float(opens[i]), float(highs[i]),
         float(lows[i]), float(closes[i]), float(vols[i] or 0.0),
         float(spreads[i]) if spreads[i] is not None else None, 1)
        for i in range(len(times))
    ]
    with _lock:
        conn = _connect(db_path)
        try:
            conn.executemany(
                """
                INSERT OR REPLACE INTO candles
                (symbol, timeframe, time_utc, open, high, low, close, volume, spread, complete)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
            return len(rows)
        finally:
            conn.close()


def load_candles(symbol, timeframe, limit=500, db_path=None):
    """Load cached closed candles ordered oldest -> newest."""
    with _lock:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """
                SELECT time_utc, open, high, low, close, volume, spread
                FROM candles WHERE symbol = ? AND timeframe = ? AND complete = 1
                ORDER BY time_utc DESC LIMIT ?
                """,
                (symbol, timeframe, int(limit)),
            )
            rows = list(reversed(cur.fetchall()))
        finally:
            conn.close()
    if not rows:
        return None
    out = {"time": [], "open": [], "high": [], "low": [], "close": [], "vol": []}
    has_spread = any(r["spread"] is not None for r in rows)
    if has_spread:
        out["spread"] = []
    for r in rows:
        out["time"].append(int(r["time_utc"]))
        out["open"].append(float(r["open"]))
        out["high"].append(float(r["high"]))
        out["low"].append(float(r["low"]))
        out["close"].append(float(r["close"]))
        out["vol"].append(float(r["volume"] or 0.0))
        if has_spread:
            out["spread"].append(float(r["spread"]) if r["spread"] is not None else None)
    return out


def get_candle_archive_stats(symbol="BIQUOTE_XAUUSD", db_path=None):
    """Return per-timeframe permanent archived candle counts and UTC time bounds from SQLite."""
    with _lock:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT timeframe, COUNT(*) AS bars, MIN(time_utc) AS oldest_ts, MAX(time_utc) AS newest_ts
                FROM candles
                WHERE symbol = ? AND complete = 1
                GROUP BY timeframe
                ORDER BY timeframe
                """,
                (symbol,),
            ).fetchall()
        finally:
            conn.close()
    stats = {}
    for r in rows:
        o_ts = r["oldest_ts"]
        n_ts = r["newest_ts"]
        stats[str(r["timeframe"])] = {
            "bars": int(r["bars"] or 0),
            "oldest_utc": datetime.fromtimestamp(int(o_ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if o_ts else None,
            "newest_utc": datetime.fromtimestamp(int(n_ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if n_ts else None,
        }
    return stats


def save_smc_objects(objects, db_path=None):
    if not objects:
        return 0
    rows = []
    for o in objects:
        if not o or not o.get("id"):
            continue
        rows.append((
            str(o["id"]), str(o.get("timeframe", "M15")), str(o.get("type", "OBJ")),
            o.get("direction"), o.get("zone_high"), o.get("zone_low"),
            o.get("anchor_time"), o.get("confirmed_time"), o.get("status", "active"),
            int(o.get("touches", 0) or 0), json.dumps(o.get("meta") or {}, default=str),
        ))
    if not rows:
        return 0
    with _lock:
        conn = _connect(db_path)
        try:
            conn.executemany(
                """
                INSERT OR REPLACE INTO smc_objects
                (obj_id, timeframe, obj_type, direction, zone_high, zone_low,
                 anchor_time, confirmed_time, status, touches, meta_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
            return len(rows)
        finally:
            conn.close()


def record_signal(result, strategy=None, score=None, expiry_ts=None, db_path=None):
    if not result or not result.get("key"):
        return False
    a4 = result.get("agent_4") or {}
    ict = result.get("ict_strategy") or {}
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    meta = {
        "grade": result.get("grade"),
        "decision": result.get("decision"),
        "score_breakdown": ict.get("score_breakdown"),
        "strategy_tags": ict.get("strategy_tags"),
    }
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO signals
                (signal_key, ts_utc, symbol, side, strategy, score, grade, entry, sl, tp1, tp2, tp3,
                 lot, units, risk_usd, expiry_ts, status, meta_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result["key"], ts_utc, result.get("symbol"), result.get("side"),
                    strategy or ict.get("primary_strategy"),
                    score if score is not None else result.get("confluence_score"),
                    result.get("grade"), a4.get("entry"), a4.get("sl"),
                    a4.get("tp1"), a4.get("tp2"), a4.get("tp3"),
                    a4.get("lot"), a4.get("units"), a4.get("risk_usd"),
                    expiry_ts, "SIGNAL", json.dumps(meta, default=str),
                ),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def record_signal_update(signal_key, event, price=None, r_at_event=None, note=None, db_path=None):
    if not signal_key:
        return
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                "INSERT INTO signal_updates (signal_key, ts_utc, event, price, r_at_event, note) VALUES (?, ?, ?, ?, ?, ?)",
                (signal_key, ts_utc, event, price, r_at_event, note),
            )
            if event in ("WIN_TP2", "WIN_TP1_BE", "WIN_TP1_SL", "BREAKEVEN", "LOSS_SL", "EXPIRED"):
                conn.execute(
                    "UPDATE signals SET status = ?, r_realized = ? WHERE signal_key = ?",
                    (event, r_at_event, signal_key),
                )
            elif event in ("WIN_TP1", "ACTIVE"):
                conn.execute("UPDATE signals SET status = ? WHERE signal_key = ?", (event, signal_key))
            conn.commit()
        finally:
            conn.close()


def record_scan(res_buy, res_sell, source=None, db_path=None):
    """Log scan summary plus any near-miss / rejected setup details to SQLite."""
    if getattr(source, "diag_disabled", False):
        return
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    ref = res_buy or res_sell or {}
    a1 = ref.get("agent_1") or {}
    a3 = ref.get("agent_3") or {}
    adx_val = a3.get("adx_1h")
    regime = "TREND" if (adx_val is not None and adx_val >= getattr(cfg, "ADX_TREND_MIN", 20.0)) else a3.get("trend_4h", "UNKNOWN")
    sess_name = (a1.get("session") or {}).get("name", "?")
    buy_state = (res_buy or {}).get("decision", "NONE")[:120]
    sell_state = (res_sell or {}).get("decision", "NONE")[:120]

    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO scan_logs (ts_utc, symbol, timeframe, regime, session_name, buy_state, sell_state, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts_utc, getattr(source, "symbol", "XAUUSD"), "M15", regime, sess_name, buy_state, sell_state,
                 (res_sell or res_buy or {}).get("decision", "")[:240]),
            )
            for res in (res_buy, res_sell):
                if not res:
                    continue
                if res.get("approved"):
                    continue
                # Store non-trivial rejections where at least sweep or hard risk check occurred
                if (res.get("agent_3") or {}).get("sweep_reclaimed") or res.get("hard_failures"):
                    ict = res.get("ict_strategy") or {}
                    reasons = list(res.get("hard_failures") or []) + list(res.get("confirm_failures") or [])
                    gate = "HARD_GATE" if res.get("hard_failures") else "CONFIRMATION"
                    conn.execute(
                        """
                        INSERT INTO rejected_setups (ts_utc, side, strategy, score, gate_failed, reasons_json)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (ts_utc, res.get("side"), ict.get("primary_strategy"), res.get("confluence_score"),
                         gate, json.dumps(reasons, default=str)),
                    )
            conn.commit()
        except Exception as e:
            print(f"[DB STORE WARN] record_scan: {e}")
        finally:
            conn.close()


def get_recent_rejected(limit=20, db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "SELECT ts_utc, side, strategy, score, gate_failed, reasons_json FROM rejected_setups ORDER BY id DESC LIMIT ?",
                (int(limit),),
            )
            return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()


def record_health_event(component, status, latency_ms=None, detail="", db_path=None):
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                "INSERT INTO health_events (ts_utc, component, status, latency_ms, detail) VALUES (?, ?, ?, ?, ?)",
                (ts_utc, str(component), str(status), latency_ms, str(detail)[:400]),
            )
            conn.commit()
        finally:
            conn.close()


def record_backtest_run(strategy_version, dataset_name, stats, report_obj=None, db_path=None):
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stats = stats or {}
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO backtest_runs
                (ts_utc, strategy_version, dataset_name, n_trades, win_rate, profit_factor, expectancy_r, max_dd_r, net_r, report_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts_utc, str(strategy_version), str(dataset_name),
                    int(stats.get("n") or 0), float(stats.get("win_pct") or 0.0),
                    float(stats.get("pf") or 0.0), float(stats.get("exp_r") or stats.get("expectancy_r") or 0.0),
                    float(stats.get("max_dd_r") or 0.0), float(stats.get("total_r") or 0.0),
                    json.dumps(report_obj or stats, default=str),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def record_forward_test_run(summary, db_path=None):
    with _lock:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO forward_test_runs
                (run_id, started_utc, ended_utc, source_class, duration_min, signals_count, trades_count, unresolved_count, net_r, status, report_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(summary.get("run_id")),
                    str(summary.get("started_utc")),
                    str(summary.get("ended_utc") or ""),
                    str(summary.get("source_class") or "VERIFIED_OANDA_PRACTICE"),
                    int(summary.get("duration_min") or 0),
                    int(summary.get("signals_count") or 0),
                    int(summary.get("trades_count") or 0),
                    int(summary.get("unresolved_count") or 0),
                    float(summary.get("net_r") or 0.0),
                    str(summary.get("status") or "RUNNING"),
                    json.dumps(summary, default=str),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def check_db_health(db_path=None):
    try:
        path = get_db_path(db_path)
        with _lock:
            conn = _connect(path)
            try:
                ok = conn.execute("PRAGMA quick_check").fetchone()[0]
                sig_cnt = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
                mig_cnt = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
                return {"healthy": ok == "ok", "integrity": ok, "signals_rows": sig_cnt, "migrations_applied": mig_cnt, "db_path": path}
            finally:
                conn.close()
    except Exception as e:
        return {"healthy": False, "error": str(e)}
