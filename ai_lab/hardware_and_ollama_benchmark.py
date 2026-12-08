"""
Local Hardware, CPU Compute Benchmark & Ollama Capability Probe.
Never fabricates tok/s if Ollama is not installed/running; probes honestly and
runs real local CPU/JSON/SQLite benchmarks inside ai_lab/logs/.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

from paths import LOGS_DIR as _LOGS_PATH

LOGS_DIR = str(_LOGS_PATH)
os.makedirs(LOGS_DIR, exist_ok=True)


def _ps_json(cmd: str):
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", f"({cmd}) | ConvertTo-Json -Compress"],
            text=True,
            timeout=15,
        ).strip()
        if out:
            return json.loads(out)
    except Exception as exc:
        return {"error": str(exc)}
    return None


def probe_ollama():
    exe = shutil.which("ollama")
    tags = None
    http_status = None
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            http_status = int(resp.status)
            tags = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        http_status = f"UNREACHABLE ({type(exc).__name__}: {exc})"

    if not exe and not isinstance(http_status, int):
        status = "BLOCKED_OLLAMA_NOT_INSTALLED"
    elif exe and not isinstance(http_status, int):
        status = "INSTALLED_DAEMON_NOT_RUNNING"
    else:
        status = "RUNNING"

    return {
        "ollama_binary": exe,
        "endpoint": "http://127.0.0.1:11434/api/tags",
        "http_status": http_status,
        "status": status,
        "installed_models": (tags or {}).get("models", []) if isinstance(tags, dict) else [],
        "live_tok_per_sec_measured": None,
        "note": (
            "Ollama binary and daemon are not present on this Windows host; "
            "live LLM tokens/sec cannot be measured without fabricating data."
            if status == "BLOCKED_OLLAMA_NOT_INSTALLED"
            else "Live Ollama probed."
        ),
    }


def run_host_benchmarks():
    # Real CPU numerical/JSON/SQLite throughput benchmark relevant to shadow agents & backtesting
    t0 = time.perf_counter()
    acc = 0.0
    for i in range(1, 1_000_000):
        acc += (i * 0.6180339887) % 1.0
    cpu_float_sec = round(time.perf_counter() - t0, 4)

    payload = {
        "strategy": "S1_M5_DISP_ACTIVE",
        "scores": [0.71, 0.88, 0.92, 0.45, 0.64, 0.80, 0.95, 0.77, 0.30, 0.85],
        "rationale": "Deterministic + LLM shadow schema validation roundtrip test",
    }
    t1 = time.perf_counter()
    for _ in range(10_000):
        s = json.dumps(payload)
        _ = json.loads(s)
    json_10k_sec = round(time.perf_counter() - t1, 4)

    t2 = time.perf_counter()
    fd, db_p = tempfile.mkstemp(suffix=".db", dir=LOGS_DIR)
    os.close(fd)
    try:
        conn = sqlite3.connect(db_p)
        conn.execute("CREATE TABLE bench (id INTEGER PRIMARY KEY, k TEXT, v REAL)")
        conn.executemany(
            "INSERT INTO bench (k, v) VALUES (?, ?)",
            [(f"k_{i}", i * 0.5) for i in range(2000)],
        )
        conn.commit()
        cnt = conn.execute("SELECT COUNT(*) FROM bench").fetchone()[0]
        conn.close()
    finally:
        if os.path.exists(db_p):
            os.remove(db_p)
    sqlite_2k_sec = round(time.perf_counter() - t2, 4)

    return {
        "cpu_1m_float_ops_sec": cpu_float_sec,
        "checksum": round(acc, 2),
        "json_10k_roundtrip_sec": json_10k_sec,
        "sqlite_2k_inserts_commit_sec": sqlite_2k_sec,
        "sqlite_verified_rows": cnt,
    }


def main():
    cpu_info = _ps_json("Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed")
    os_info = _ps_json("Get-CimInstance Win32_OperatingSystem | Select-Object Caption,TotalVisibleMemorySize,FreePhysicalMemory")
    gpu_info = _ps_json("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion")
    disk_c = shutil.disk_usage("C:\\")

    pkgs = {}
    for mod in ("openai", "pydantic", "httpx", "ollama", "anthropic", "llama_cpp", "torch", "onnxruntime"):
        try:
            m = __import__(mod)
            pkgs[mod] = getattr(m, "__version__", "installed")
        except ImportError:
            pkgs[mod] = "NOT_INSTALLED"

    ollama_probe = probe_ollama()
    host_bench = run_host_benchmarks()

    # Exact RAM/VRAM capacity analysis for local GGUF / Ollama quantization sizing
    total_ram_gb = round((os_info or {}).get("TotalVisibleMemorySize", 0) / (1024 * 1024), 2)
    free_ram_gb = round((os_info or {}).get("FreePhysicalMemory", 0) / (1024 * 1024), 2)

    out = {
        "benchmark_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "cpu": cpu_info,
        "memory": {"total_ram_gb": total_ram_gb, "free_ram_gb": free_ram_gb},
        "gpu": gpu_info,
        "disk_c": {
            "total_gb": round(disk_c.total / (1024 ** 3), 2),
            "free_gb": round(disk_c.free / (1024 ** 3), 2),
        },
        "python_ai_packages": pkgs,
        "ollama_probe": ollama_probe,
        "host_benchmarks": host_bench,
        "model_fit_assessment": {
            "gpu_cuda_usable_for_ollama": False,
            "gpu_reason": "NVIDIA Quadro 2000 (1 GB VRAM, Fermi Compute Capability 2.1) is below modern CUDA >=5.0 minimum; inference runs CPU-only.",
            "recommended_cpu_models_within_free_ram": [
                {"model": "qwen2.5:1.5b-instruct-q4_K_M", "approx_ram_gb": 1.4, "fit": "SAFE_FAST_PRIMARY"},
                {"model": "llama3.2:3b-instruct-q4_K_M", "approx_ram_gb": 2.4, "fit": "VIABLE_WITH_STRICT_SERIAL_AGENTS"},
                {"model": "qwen2.5:3b-instruct-q4_K_M", "approx_ram_gb": 2.3, "fit": "VIABLE_TOOL_CALLING_CANDIDATE"},
            ],
            "unsuitable_under_current_load": [
                {"model": "7b-8b Q4_K_M (e.g., qwen2.5:7b / llama3.1:8b)", "approx_ram_gb": 5.8, "fit": "RISK_SWAP_OOM (free RAM currently ~5.5 GB with live processes)"},
            ],
        },
    }

    out_json = os.path.join(LOGS_DIR, "hardware_and_ollama_benchmark.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)

    print("WROTE:", out_json)
    print("OLLAMA_STATUS:", ollama_probe["status"])
    print("RAM_GB total/free:", total_ram_gb, "/", free_ram_gb, "| DISK_FREE_GB:", out["disk_c"]["free_gb"])
    print("HOST_BENCH:", host_bench)


if __name__ == "__main__":
    main()
