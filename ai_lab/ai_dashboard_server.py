"""
AI Agent Control Center HTTP Server (http://127.0.0.1:5046).
Backed purely by durable ai_memory.db, live Ollama /api/tags, live Biquote continuous service JSON,
and Windows CPU/RAM telemetry. Zero simulated/fake metrics or accuracy numbers.
"""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from socketserver import ThreadingMixIn

from paths import AI_MEMORY_DB, FORWARD_TEST_STATE_JSON, GOLD_FIX_DIR, LOGS_DIR, WEB_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

from llm_client import LLMClient
from memory_store import MemoryStore


def _read_json_if_exists(path: Path) -> dict | list:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


_TELEMETRY_CACHE: dict = {}
_TELEMETRY_CACHE_TS: float = 0.0
_SCEN_AI_LOCK = threading.Lock()
_SCEN_AI_CACHE: dict[tuple, dict] = {}
_SCEN_AI_INFLIGHT: set[tuple] = set()
_SHARED_LLM = LLMClient()


def _det_ai_gate(s: dict) -> dict:
    st = str(s.get("status") or "WATCHING")
    if st in ("INVALIDATED", "DEMAND_BROKEN"):
        return {"decision": "SKIP", "source": "DET_GATE", "reason": str(s.get("verdict") or st), "latency_ms": 0.0}
    if st == "TRIGGER_READY":
        tag = "CAUTION_COUNTER_H1" if "Counter" in str(s.get("bias_tag") or "") else "TREND_ALIGNED"
        return {"decision": "TAKE", "source": "DET_GATE", "reason": f"{tag}: trigger + M5 confirm met", "latency_ms": 0.0}
    if st in ("AT_ZONE_WAIT_CONFIRM", "CONFIRMED_WAIT_PULLBACK"):
        return {"decision": "WAIT", "source": "DET_GATE", "reason": str(s.get("verdict") or st), "latency_ms": 0.0}
    return {"decision": "WAIT", "source": "DET_GATE", "reason": str(s.get("verdict") or "Price not at trigger zone"), "latency_ms": 0.0}


def _bg_eval_ai_gate(cache_key: tuple, scen: dict) -> None:
    try:
        t0 = time.perf_counter()
        det = _det_ai_gate(scen)
        st = str(scen.get("status") or "")
        prompt = (
            "Reply ONLY with valid JSON having keys 'decision' (TAKE, WAIT, or SKIP) and 'reason' (a brief factual explanation). "
            f"Scenario={scen.get('title')}, Side={scen.get('side')}, Bias={scen.get('bias_tag')}, Status={st}, "
            f"Mid={scen.get('live_mid')}, Zone={scen.get('zone_low')}-{scen.get('zone_high')}, SL={scen.get('sl')}, "
            f"TP1={scen.get('tp1')}, Inval={scen.get('invalidation')}, RVOL15={scen.get('rvol15')}, "
            f"RvolOk={scen.get('rvol_ok')}, M5ConfirmOk={scen.get('m5_confirm_ok')}. "
            "Rule: Never output TAKE unless Status is TRIGGER_READY and both RvolOk and M5ConfirmOk are true."
        )
        res = _SHARED_LLM.chat_with_tools(
            [{"role": "user", "content": prompt}],
            max_turns=1,
            fmt="json",
            num_predict=80,
            num_ctx=1024,
        )
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        parsed = {}
        try:
            parsed = json.loads(str(res.get("content") or "{}"))
        except Exception:
            parsed = {}
        dec = str(parsed.get("decision") or "").upper()
        if dec not in ("TAKE", "WAIT", "SKIP"):
            dec = det["decision"]
        # Hard deterministic guardrail: LLM can never force TAKE before trigger+M5+RVOL confirm
        if dec == "TAKE" and (st != "TRIGGER_READY" or not scen.get("rvol_ok", True) or not scen.get("m5_confirm_ok", False)):
            dec = det["decision"]
        raw_rsn = str(parsed.get("reason") or "").strip()
        if not raw_rsn or "14 words" in raw_rsn.lower() or "brief factual" in raw_rsn.lower():
            raw_rsn = det["reason"]
        out = {
            "decision": dec,
            "source": "OLLAMA_LIVE+DET_GUARD" if res.get("engine_mode") == "OLLAMA_LIVE" else "DET_GATE",
            "reason": raw_rsn[:110],
            "latency_ms": lat,
        }
        with _SCEN_AI_LOCK:
            if len(_SCEN_AI_CACHE) > 64:
                _SCEN_AI_CACHE.clear()
            _SCEN_AI_CACHE[cache_key] = out
    except Exception:
        pass
    finally:
        with _SCEN_AI_LOCK:
            _SCEN_AI_INFLIGHT.discard(cache_key)


def _fetch_conditional_scenarios() -> dict:
    desk_port = int(os.environ.get("GOLD_DESK_PORT", "5045"))
    url = f"http://127.0.0.1:{desk_port}/api/smc_chart?tf=15m"
    try:
        with urllib.request.urlopen(url, timeout=3.0) as r:
            data = json.loads(r.read().decode("utf-8"))
        scenarios = data.get("conditional_scenarios") or []
    except Exception as exc:
        return {"ok": False, "error": str(exc), "scenarios": []}

    enriched = []
    for s in scenarios:
        sc = dict(s)
        det = _det_ai_gate(sc)
        st = str(sc.get("status") or "WATCHING")
        key = (str(sc.get("id") or ""), int(sc.get("bar_time_sec") or 0), st)
        if st in ("AT_ZONE_WAIT_CONFIRM", "CONFIRMED_WAIT_PULLBACK", "TRIGGER_READY"):
            with _SCEN_AI_LOCK:
                cached = _SCEN_AI_CACHE.get(key)
                inflight = key in _SCEN_AI_INFLIGHT
                if cached is None and not inflight:
                    _SCEN_AI_INFLIGHT.add(key)
                    threading.Thread(target=_bg_eval_ai_gate, args=(key, sc), daemon=True).start()
            sc["ai_gate"] = cached if cached is not None else {**det, "pending_llm": True}
        else:
            sc["ai_gate"] = det
        enriched.append(sc)
    return {"ok": True, "gold_desk_port": desk_port, "scenarios": enriched}


def _get_host_telemetry() -> dict:
    global _TELEMETRY_CACHE, _TELEMETRY_CACHE_TS
    now = time.monotonic()
    if _TELEMETRY_CACHE and (now - _TELEMETRY_CACHE_TS) < 10.0:
        return _TELEMETRY_CACHE
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "$os=Get-CimInstance Win32_OperatingSystem; $cpu=Get-CimInstance Win32_Processor | Select-Object -First 1 LoadPercentage; @{total_gb=[math]::Round($os.TotalVisibleMemorySize/1MB,2); free_gb=[math]::Round($os.FreePhysicalMemory/1MB,2); cpu_pct=$cpu.LoadPercentage} | ConvertTo-Json -Compress",
            ],
            text=True,
            timeout=5,
        ).strip()
        if out:
            _TELEMETRY_CACHE = json.loads(out)
            _TELEMETRY_CACHE_TS = now
        return _TELEMETRY_CACHE
    except Exception:
        return _TELEMETRY_CACHE or {}


class ThreadingHTTPServer(ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


class ControlCenterHandler(http.server.BaseHTTPRequestHandler):
    store = MemoryStore(db_path=AI_MEMORY_DB)
    llm = LLMClient()

    def _send_json(self, obj: dict | list, code: int = 200) -> None:
        raw = json.dumps(obj, indent=2, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, path: Path) -> None:
        if not path.exists():
            self.send_error(404, "UI index missing")
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            return self._send_html(WEB_DIR / "index.html")
        if p == "/api/health":
            probe = self.llm.probe_live_endpoint()
            return self._send_json({"ok": True, "ollama": probe, "memory_stats": self.store.get_stats()})
        if p == "/api/overview":
            probe = self.llm.probe_live_endpoint()
            cont = _read_json_if_exists(LOGS_DIR / "continuous_shadow_comparison.json")
            ft = _read_json_if_exists(FORWARD_TEST_STATE_JSON)
            bench = _read_json_if_exists(LOGS_DIR / "local_model_benchmark.json")
            feas_v2 = _read_json_if_exists(LOGS_DIR / "daily_10_signal_v2.json")
            shad = _read_json_if_exists(LOGS_DIR / "shadow_comparison.json")
            return self._send_json({
                "ollama": probe,
                "memory_stats": self.store.get_stats(),
                "host_telemetry": _get_host_telemetry(),
                "continuous_shadow": cont,
                "forward_test_baseline": {
                    "run_id": ft.get("run_id") if isinstance(ft, dict) else None,
                    "status": ft.get("status") if isinstance(ft, dict) else None,
                    "total_scans": ft.get("total_scans") if isinstance(ft, dict) else None,
                    "buy_signals": ft.get("buy_signals") if isinstance(ft, dict) else None,
                    "sell_signals": ft.get("sell_signals") if isinstance(ft, dict) else None,
                    "wait_decisions": ft.get("wait_decisions") if isinstance(ft, dict) else None,
                },
                "model_benchmark": bench,
                "daily_10_target_research": (feas_v2.get("v2_verdict") if isinstance(feas_v2, dict) else {}),
                "shadow_historical_ab": {
                    "18m_oos": shad.get("historical_18m_oos_comparison") if isinstance(shad, dict) else {},
                    "40d": shad.get("recent_40d_comparison") if isinstance(shad, dict) else {},
                },
            })
        if p == "/api/tasks":
            return self._send_json({"tasks": self.store.get_recent_tasks(limit=40), "findings": self.store.get_recent_findings(limit=40)})
        if p == "/api/tools":
            return self._send_json({"tool_executions": self.store.get_recent_tools(limit=60)})
        if p == "/api/conditional_scenarios":
            return self._send_json(_fetch_conditional_scenarios())
        if p == "/api/setups":
            cs_data = _fetch_conditional_scenarios()
            return self._send_json({
                "upcoming_setups": self.store.get_recent_setups(limit=20),
                "validations": self.store.get_recent_validations(limit=30),
                "conditional_scenarios": cs_data.get("scenarios", []),
            })
        if p == "/api/phase4":
            cont = _read_json_if_exists(LOGS_DIR / "continuous_shadow_comparison.json")
            ft = _read_json_if_exists(FORWARD_TEST_STATE_JSON)
            orig_ft = _read_json_if_exists(GOLD_FIX_DIR / "logs" / "forward_tests" / "fwd_20261203_233538_40c8b9.json")
            mm = _read_json_if_exists(LOGS_DIR / "missed_four_moves_forensic.json")
            eo = _read_json_if_exists(LOGS_DIR / "entry_optimization_study.json")
            b100 = _read_json_if_exists(LOGS_DIR / "advanced_ai_benchmark_100.json")
            reg = _read_json_if_exists(LOGS_DIR / "experiment_registry.json")
            v4 = _read_json_if_exists(LOGS_DIR / "daily_10_signal_v4.json")
            aud = _read_json_if_exists(LOGS_DIR / "data_archive_audit.json")
            cov = _read_json_if_exists(LOGS_DIR / "pre_signal_coverage_benchmark.json")
            aq = _read_json_if_exists(LOGS_DIR / "autonomous_quant_research.json")

            # Strategy rejection reasons breakdown from active state
            rej_counts: dict[str, int] = {}
            for r in ((ft.get("scan_records") if isinstance(ft, dict) else None) or []):
                if r.get("decision") == "WAIT" and r.get("rejection_reason"):
                    k_r = str(r["rejection_reason"])[:100]
                    rej_counts[k_r] = rej_counts.get(k_r, 0) + 1

            return self._send_json({
                "upcoming_setups": self.store.get_recent_setups(limit=10),
                "daily_signal_target_vs_actual": {
                    "target_range": "8-12/day",
                    "live_unique_today": ((ft.get("buy_signals", 0) or 0) + (ft.get("sell_signals", 0) or 0)) if isinstance(ft, dict) else 0,
                    "sustainable_verdict": v4.get("sustainable_frequency_verdict") if isinstance(v4, dict) else None,
                    "is_qualified": v4.get("qualified_from_IS_TRAIN") if isinstance(v4, dict) else [],
                },
                "strategy_rejection_reasons": rej_counts,
                "expired_entry_investigations": eo.get("live_expired_forensic") if isinstance(eo, dict) else [],
                "missed_movement_investigations": mm.get("events_forensic") if isinstance(mm, dict) else [],
                "ai_benchmark_100": b100.get("benchmarks") if isinstance(b100, dict) else [],
                "ai_verification_stats": (aq.get("final_verifier_verdict") if isinstance(aq, dict) else {}),
                "agent_research_tasks": self.store.get_recent_tasks(limit=25),
                "historical_experiments": reg.get("experiments") if isinstance(reg, dict) else [],
                "six_track_live_paper": cont.get("six_tracks_live_paper") if isinstance(cont, dict) else {},
                "active_market_durations": {
                    "current_run": {
                        "run_id": ft.get("run_id") if isinstance(ft, dict) else None,
                        "status": ft.get("status") if isinstance(ft, dict) else None,
                        "wall_clock_elapsed_min": ft.get("wall_clock_elapsed_min") if isinstance(ft, dict) else None,
                        "market_active_duration_min": ft.get("market_active_duration_min") if isinstance(ft, dict) else None,
                        "verified_observation_duration_min": ft.get("verified_observation_duration_min") if isinstance(ft, dict) else None,
                        "target_min": ft.get("duration_min") if isinstance(ft, dict) else None,
                    },
                    "audited_orig_4h": {
                        "run_id": orig_ft.get("run_id") if isinstance(orig_ft, dict) else None,
                        "active_scans_min": round((int(orig_ft.get("active_market_scans", 0)) * 15.0) / 60.0, 2) if isinstance(orig_ft, dict) else None,
                        "reclassified": "INCOMPLETE_144_OF_240_ACTIVE_MIN",
                    },
                },
                "data_gaps_and_health": aud,
                "pre_signal_coverage": cont.get("pre_signal_coverage") if isinstance(cont, dict) else {},
                "pre_signal_replay_coverage": cov,
                "research_qualification": {
                    "qualified_sleeves": v4.get("qualified_from_IS_TRAIN") if isinstance(v4, dict) else [],
                    "walk_forward": v4.get("walk_forward") if isinstance(v4, dict) else {},
                    "portfolios": v4.get("portfolios") if isinstance(v4, dict) else {},
                },
            })
        if p == "/api/investigations":
            return self._send_json({
                "incidents": self.store.get_recent_incidents(limit=25),
                "sl_investigations": self.store.get_recent_sl_investigations(limit=25),
                "patches": self.store.get_recent_patches(limit=20),
            })
        return self._send_json({"error": "Not found"}, code=404)

    def log_message(self, format, *args):
        return


def main():
    port = int(os.environ.get("AI_DASHBOARD_PORT", "5046"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), ControlCenterHandler)
    print(f"AI Control Center listening on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
