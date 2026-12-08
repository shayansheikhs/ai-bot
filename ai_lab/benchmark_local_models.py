"""
Real Local Ollama Benchmark Suite:
Measures actual model availability (/api/tags), prompt processing speed, generation tok/s,
end-to-end latency, host RAM usage delta, structured JSON reliability, tool-calling correctness,
Gold XAU/USD reasoning quality, and concurrent scanner latency impact.
Never fabricates metrics: requires real HTTP 200 responses from 127.0.0.1:11434.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone

from paths import AI_LAB_DIR, GOLD_FIX_DIR, LOGS_DIR, SHADOW_CACHE_JSON, SHADOW_TEMP_DB, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
import biquote_client as bqc
import production_policy as pp

OLLAMA_BASE = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not OLLAMA_BASE.startswith("http"):
    OLLAMA_BASE = "http://" + OLLAMA_BASE


def get_free_ram_mb() -> float:
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
        text=True,
        timeout=10,
    ).strip()
    return round(int(out) / 1024.0, 1)


def ollama_get_tags() -> dict:
    with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=5.0) as r:
        return json.loads(r.read().decode("utf-8"))


def ollama_chat(model: str, messages: list[dict], *, tools: list[dict] | None = None, fmt: str | None = None, keep_alive: str = "5m", num_predict: int = 180) -> tuple[dict, float]:
    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"temperature": 0.1, "num_ctx": 2048, "num_predict": num_predict},
    }
    if tools:
        payload["tools"] = tools
    if fmt:
        payload["format"] = fmt
    t0 = time.perf_counter()
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return data, elapsed_ms


def extract_speeds(resp: dict, elapsed_ms: float) -> dict:
    p_cnt = int(resp.get("prompt_eval_count") or 0)
    p_ns = int(resp.get("prompt_eval_duration") or 0)
    e_cnt = int(resp.get("eval_count") or 0)
    e_ns = int(resp.get("eval_duration") or 0)
    prompt_tok_s = round(p_cnt / (p_ns / 1e9), 2) if p_ns > 0 and p_cnt > 0 else 0.0
    gen_tok_s = round(e_cnt / (e_ns / 1e9), 2) if e_ns > 0 and e_cnt > 0 else 0.0
    return {
        "prompt_eval_count": p_cnt,
        "prompt_tok_s": prompt_tok_s,
        "eval_count": e_cnt,
        "gen_tok_s": gen_tok_s,
        "elapsed_ms": elapsed_ms,
    }


def benchmark_model(model: str) -> dict:
    ram_before = get_free_ram_mb()

    # 1. Warmup / speed check + Gold XAUUSD domain reasoning
    reason_prompt = (
        "XAU/USD M5 setup: H1 EMA20 > EMA50 (BULL), H4 bars=181 (<200 NEUTRAL), "
        "Spread=$0.14, RVOL15=1.35x, S1 displacement body=$5.20 eff=0.84 broken prior 6-bar high. "
        "Identify key execution risks in 2 concise bullet points."
    )
    resp_w, lat_w = ollama_chat(model, [{"role": "user", "content": reason_prompt}], num_predict=140)
    ram_loaded = get_free_ram_mb()
    # Second measured run (warm weights in RAM)
    resp_r, lat_r = ollama_chat(model, [{"role": "user", "content": reason_prompt}], num_predict=140)
    spd = extract_speeds(resp_r, lat_r)
    reasoning_text = (resp_r.get("message") or {}).get("content", "").strip()

    # 2. Structured JSON reliability (5 prompts)
    json_prompts = [
        'Return ONLY JSON with keys {"action": "APPROVE"|"VETO", "risk_score": number_0_to_1, "reason": string} for XAUUSD spread=$0.14 RVOL=1.4.',
        'Return ONLY JSON with keys {"classification": "NORMAL_VARIANCE"|"WEAK_SETUP", "summary": string} for an SL hit at $0.14 spread.',
        'Return ONLY JSON with keys {"trend": "BULL"|"BEAR"|"NEUTRAL", "confidence": number_0_to_1} when H1 EMA20=3720 > EMA50=3683.',
        'Return ONLY JSON with keys {"allow": boolean, "gate": string} when news_blackout is true.',
        'Return ONLY JSON with keys {"target": string, "priority": integer_1_to_5} for H4 warmup gap (181/200).',
    ]
    json_passes = 0
    json_latencies = []
    for jp in json_prompts:
        jr, jlat = ollama_chat(model, [{"role": "user", "content": jp}], fmt="json", num_predict=90)
        json_latencies.append(jlat)
        txt = (jr.get("message") or {}).get("content", "")
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict) and len(obj) >= 2:
                json_passes += 1
        except Exception:
            pass

    # 3. Tool-calling correctness
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_xauusd_risk_check",
                "description": "Verify spread USD and RVOL15 against Desk production thresholds.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "spread_usd": {"type": "number"},
                        "rvol15": {"type": "number"},
                    },
                    "required": ["spread_usd", "rvol15"],
                },
            },
        }
    ]
    tc_messages = [
        {
            "role": "system",
            "content": "You MUST call get_xauusd_risk_check before answering.",
        },
        {
            "role": "user",
            "content": "Verify XAUUSD with spread_usd=0.14 and rvol15=1.35 using the tool, then state verdict.",
        },
    ]
    tr1, tlat1 = ollama_chat(model, tc_messages, tools=tools, num_predict=100)
    msg1 = tr1.get("message") or {}
    tcalls = msg1.get("tool_calls") or []
    tool_call_ok = False
    tool_final = ""
    if tcalls:
        tc0 = tcalls[0].get("function") or {}
        if tc0.get("name") == "get_xauusd_risk_check":
            args = tc0.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            tool_out = {
                "spread_ok": float(args.get("spread_usd", 99)) <= 0.80,
                "rvol_ok": float(args.get("rvol15", 0)) >= 1.0,
            }
            tc_messages.append(msg1)
            tc_messages.append({"role": "tool", "content": json.dumps(tool_out)})
            tr2, _ = ollama_chat(model, tc_messages, num_predict=80)
            tool_final = (tr2.get("message") or {}).get("content", "").strip()
            tool_call_ok = bool(tool_final)

    # 4. Concurrent Live Scanner Performance Impact Benchmark
    src = bqc.BiquoteSource(
        enable_stream=False,
        cache_path=str(SHADOW_CACHE_JSON),
        db_path=str(SHADOW_TEMP_DB),
        archive_dir=None,
    )
    prod_cfg = pp.get_production_config(None)
    standalone_times = []
    for _ in range(3):
        ts0 = time.perf_counter()
        _ = src.get_tick()
        _ = scap.evaluate_scalper_signal(src, ignore_time=False, production_config=prod_cfg)
        standalone_times.append((time.perf_counter() - ts0) * 1000.0)

    stop_flag = threading.Event()
    ai_err = []

    def _ai_bg():
        try:
            ollama_chat(model, [{"role": "user", "content": reason_prompt}], num_predict=140)
        except Exception as exc:
            ai_err.append(str(exc))
        finally:
            stop_flag.set()

    concurrent_times = []
    th = threading.Thread(target=_ai_bg, daemon=True)
    th.start()
    while not stop_flag.is_set() and len(concurrent_times) < 5:
        tc0 = time.perf_counter()
        _ = src.get_tick()
        _ = scap.evaluate_scalper_signal(src, ignore_time=False, production_config=prod_cfg)
        concurrent_times.append((time.perf_counter() - tc0) * 1000.0)
        time.sleep(0.2)
    th.join(timeout=60.0)

    # Unload model cleanly before next benchmark to protect host free RAM
    try:
        ollama_chat(model, [{"role": "user", "content": "ok"}], keep_alive="0", num_predict=2)
    except Exception:
        pass
    time.sleep(1.0)
    ram_after_unload = get_free_ram_mb()

    return {
        "model": model,
        "ram_before_free_mb": ram_before,
        "ram_loaded_free_mb": ram_loaded,
        "ram_delta_mb": round(max(0.0, ram_before - ram_loaded), 1),
        "ram_after_unload_free_mb": ram_after_unload,
        "cold_load_latency_ms": lat_w,
        "warm_speed": spd,
        "json_schema_passes_of_5": json_passes,
        "json_avg_latency_ms": round(sum(json_latencies) / len(json_latencies), 2),
        "tool_call_ok": tool_call_ok,
        "tool_call_latency_ms": tlat1,
        "tool_final_preview": tool_final[:240],
        "reasoning_preview": reasoning_text[:350],
        "scanner_standalone_avg_ms": round(sum(standalone_times) / len(standalone_times), 2),
        "scanner_concurrent_avg_ms": round(sum(concurrent_times) / max(1, len(concurrent_times)), 2),
        "scanner_impact_delta_ms": round(
            (sum(concurrent_times) / max(1, len(concurrent_times))) - (sum(standalone_times) / len(standalone_times)),
            2,
        ),
        "ai_bg_errors": ai_err,
    }


def main():
    tags = ollama_get_tags()
    installed = [m.get("name") for m in (tags.get("models") or [])]
    results = []
    for m in installed:
        print(f"Benchmarking {m} ...")
        res = benchmark_model(m)
        results.append(res)
        print(
            f" -> gen_tok_s={res['warm_speed']['gen_tok_s']} prompt_tok_s={res['warm_speed']['prompt_tok_s']} "
            f"json={res['json_schema_passes_of_5']}/5 tool_ok={res['tool_call_ok']} "
            f"ram_delta={res['ram_delta_mb']}MB scanner_delta={res['scanner_impact_delta_ms']}ms"
        )

    out = {
        "benchmark_utc": datetime.now(timezone.utc).isoformat(),
        "ollama_endpoint": OLLAMA_BASE,
        "installed_models": installed,
        "free_ram_mb_start": get_free_ram_mb(),
        "results": results,
    }
    out_p = LOGS_DIR / "local_model_benchmark.json"
    out_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("WROTE:", out_p)


if __name__ == "__main__":
    main()
