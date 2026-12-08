# Local AI Hardware, Compute & Ollama Capability Benchmark

**Benchmark UTC:** `2026-12-04T00:01:04Z` (`ai_lab/logs/hardware_and_ollama_benchmark.json`)
**Host OS / Runtime:** `Windows-11-10.0.22621-SP0` | `Python 3.14.6`

---

## 1. Measured Hardware Inventory

| Resource | Measured Value | Architectural Implication |
|---|---|---|
| **CPU** | `Intel(R) Xeon(R) CPU E5-1620 v3 @ 3.50GHz` (`4` cores / `8` logical threads, `3501 MHz`) | CPU-only LLM inference bound by DDR3/DDR4 memory bandwidth (~4c/8t Haswell-EP) |
| **RAM** | **`23.95 GB` total** / **`5.48 GB` free** under current live load | Limits concurrent local GGUF footprint to `~1.4–2.5 GB` unless memory is freed |
| **GPU** | `NVIDIA Quadro 2000` (`1,073,741,824 bytes` = `1.0 GB` VRAM, driver `10.18.13.5362`) | Fermi (Compute Capability 2.1) — incompatible with modern CUDA `>= 5.0` engines; **CPU-only inference required** |
| **Disk `C:`** | `232.13 GB` total / **`48.04 GB` free** | Sufficient storage for multiple `Q4_K_M` 1.5B–3B weights (~1–2 GB each) and SQLite memory |

---

## 2. Local AI Runtime & Package Probe

- **Ollama Binary (`shutil.which("ollama")`):** `null` (not installed)
- **Ollama Endpoint (`http://127.0.0.1:11434/api/tags`):** `UNREACHABLE (URLError: <urlopen error timed out>)`
- **Status:** **`BLOCKED_OLLAMA_NOT_INSTALLED`**
- **Live Measured Tokens/Sec (`live_tok_per_sec_measured`):** **`null` (not fabricated)** — Ollama must be installed on the host and a model pulled before live inference `tok/s` can be benchmarked.
- **Installed Python Packages:**
  - Available: `openai 1.35.13`, `pydantic 2.13.4`, `httpx 0.28.1`
  - Not Installed: `ollama`, `anthropic`, `llama_cpp`, `torch`, `onnxruntime`

---

## 3. Measured Host Deterministic Compute Throughput

Executed locally via `ai_lab/hardware_and_ollama_benchmark.py`:

- **1M Floating-Point Loop (`cpu_1m_float_ops_sec`):** `0.1825s`
- **10,000 JSON Schema Roundtrips (`json_10k_roundtrip_sec`):** `0.1654s` (`< 0.02 ms` per roundtrip)
- **2,000 SQLite Row Inserts + Commit (`sqlite_2k_inserts_commit_sec`):** `0.1316s` (`2,000` rows verified)

---

## 4. Model Sizing Recommendation (Once Ollama Is Installed)

1. **Primary Fast Local Model (Recommended first install):** `qwen2.5:1.5b-instruct-q4_K_M` (`~1.4 GB` RAM) — fits comfortably inside current `5.48 GB` free RAM alongside live Biquote processes and VS Code.
2. **Higher-Quality Structured Reasoning Models (Run serially, one active at a time):** `qwen2.5:3b-instruct-q4_K_M` (`~2.3 GB` RAM) or `llama3.2:3b-instruct-q4_K_M` (`~2.4 GB` RAM).
3. **Avoid under current RAM envelope:** `7B–8B Q4_K_M` (`~5.8 GB+` with KV cache) would trigger Windows pagefile swapping or OOM against `5.48 GB` free RAM.
4. **Latency Discipline:** Because M5 bars close every 300s (`S1_M5_DISP_ACTIVE`), LLM shadow agents MUST run **only after deterministic pre-filters pass** or asynchronously on background incidents — never blocking tick polling (`<= 1.1s` Biquote SLA).
