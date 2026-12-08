# Local CPU Model Benchmark Report (`Ollama v0.40.19`)

**Measured UTC:** `2026-12-04T16:11:07Z` (`ai_lab/benchmark_local_models.py` -> `ai_lab/logs/local_model_benchmark.json`)
**SQLite Persistence:** All 3 benchmark profiles persisted into `ai_lab/ai_memory.db` (`model_benchmarks`).

---

## 1. Empirical Speed, Memory & Reliability Comparison

| Metric | `qwen2.5:0.5b` | **`qwen2.5:1.5b` (Selected Primary)** | `qwen2.5:3b` |
|---|---:|---:|---:|
| **Disk / Weight Footprint** | `397.8 MB` | **`986.1 MB`** | `1,929.9 MB` |
| **Host RAM Delta (Model Loaded)** | `538.5 MB` | **`1,153.9 MB`** | `1,878.6 MB` |
| **Cold Load + 1st Response Latency** | `8.17 s` | **`16.08 s`** | `25.13 s` |
| **Warm Generation Speed (`tok/s`)** | **`39.52 tok/s`** | **`18.09 tok/s`** | `6.21 tok/s` |
| **Prompt Processing (`tok/s`)** | **`3,853.44 tok/s`** | **`2,421.26 tok/s`** | `454.07 tok/s` |
| **Warm Inference Latency (118 in / ~120 out)** | `3,583.8 ms` | **`6,920.0 ms`** | `17,178.2 ms` |
| **Structured JSON Reliability (5/5 prompts)** | `4 / 5` (`80%`) | **`5 / 5` (`100%`)** | **`5 / 5` (`100%`)** |
| **Avg Structured JSON Latency** | `1,465.1 ms` | **`2,147.8 ms`** | `5,288.8 ms` |
| **Live Ollama Tool-Call Loop (`get_xauusd_risk_check`)** | `PASS` (`3,167.0 ms`) | **`PASS` (`4,827.3 ms`)** | `PASS` (`10,154.7 ms`) |

---

## 2. Live Trading Scanner Performance During Concurrent AI Inference

To verify that CPU-bound LLM generation never delays live XAU/USD signal scanning, `BiquoteSource.get_tick()` + `agent_scalper.evaluate_scalper_signal()` was measured standalone vs. **concurrently while a background thread executed live `/api/chat` inference**:

- **Initial Cold REST Cache Warm (First Standalone Call):** `~1,371 – 1,400 ms` (initial REST rate fetch).
- **Concurrent Cached/Streaming Deterministic Scanner Latency During Active LLM Generation:**
  - During `qwen2.5:0.5b`: **`3.51 ms`** avg (`0` errors)
  - During `qwen2.5:1.5b`: **`3.86 ms`** avg (`0` errors)
  - During `qwen2.5:3b`: **`4.17 ms`** avg (`0` errors)
- **Result:** Deterministic entry scanning stays under **`5 ms`** even while Ollama saturates CPU threads on background reasoning — confirming async decoupling eliminates AI-induced missed trades.

---

## 3. Reasoning Quality Audit & Model Selection

- **`qwen2.5:0.5b`**: Fastest (`39.52 tok/s`), `4/5` JSON, minor numerical halluncination in prose (confusing `0.15` limit in final summary) — suitable only for trivial low-stakes triage.
- **`qwen2.5:1.5b` (`SELECTED PRIMARY`)**: **`100%` JSON (`5/5`)**, clean tool invocation, `18.09 tok/s` generation, `2,421 tok/s` prompt ingestion, moderate `~1.15 GB` RAM footprint — ideal balance for autonomous multi-agent tool workflows.
- **`qwen2.5:3b`**: Deepest domain critique (accurately highlighted H4 `< 200` structural caveat and RVOL volatility risk), `100%` JSON (`5/5`), but slower at `6.21 tok/s` (`~17.2 s`/turn) — reserved for optional offline batch deep-audits when free RAM permits.
