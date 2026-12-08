# Real Local AI Connectivity Report (`Ollama v0.40.19`)

**Verified UTC:** `2026-12-04T16:11:07Z` (`ai_lab/logs/local_model_benchmark.json`)
**Runtime:** Local Ollama Server `v0.40.19` listening at `http://127.0.0.1:11434` (user-space installation at `%LOCALAPPDATA%\Programs\Ollama\ollama.exe`, no administrator escalation required)

---

## 1. Execution Topology & Hardware Fit

- **Compute Mode:** Forced **CPU-only safe execution** (`CUDA_VISIBLE_DEVICES=""`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=5m`) because the host `NVIDIA Quadro 2000` (`1 GB VRAM`, Fermi Compute Capability `2.1`) cannot execute modern CUDA `>= 5.0` kernels.
- **CPU / Memory Envelope:** `Intel(R) Xeon(R) CPU E5-1620 v3 @ 3.50GHz` (`4` cores / `8` threads), `23.95 GB` total RAM (`7.53 GB` free at benchmark start after host resume).
- **Single Shared Model Architecture:** `ai_lab/orchestrator.py` shares **one** loaded `qwen2.5:1.5b` model instance sequentially across `incident_investigator`, `quant_researcher`, `sl_investigator`, `sandbox_patcher`, and `qa_gatekeeper` — keeping memory overhead bounded at `~1.15 GB`.

---

## 2. Live Installed Models (`/api/tags` Verified)

| Model Tag | Parameter Size | Quantization | Weight Size | Context Limit | Ollama Capabilities |
|---|---|---|---:|---:|---|
| **`qwen2.5:0.5b`** | `494.03M` | `Q4_K_M` | `397.8 MB` | `32,768` | `completion`, `tools` |
| **`qwen2.5:1.5b`** *(Primary)* | `1.5B` | `Q4_K_M` | `986.1 MB` | `32,768` | `completion`, `tools` |
| **`qwen2.5:3b`** | `3.1B` | `Q4_K_M` | `1,929.9 MB` | `32,768` | `completion`, `tools` |

---

## 3. Code & Operational Fixes Applied Over Phase 1 Prototype

1. **`allow_llm_network=True` Live by Default:** `ai_lab/llm_client.py`, `shadow_runner.py`, `sl_investigator.py`, `orchestrator.py`, and `continuous_shadow_service.py` execute live Ollama HTTP `/api/chat` and `/api/tags` calls when running, while falling back fail-closed to `DETERMINISTIC_SHADOW_ENGINE` only if an endpoint is unreachable.
2. **Durable Memory (`ai_memory.db`):** Removed `shadow_runner.py`'s startup deletion; migrated to full multi-table SQLite schema with restart task recovery (`recover_interrupted_tasks`).
3. **Portable Paths (`ai_lab/paths.py`):** Eliminated hardcoded `C:\Users\...` paths across AI Lab modules.
4. **Verified Runtime Context (`ai_lab/runtime_context.py`):** Replaced hardcoded `news_blocked=False` / `emergency_stop=False` / `is_active_session=True` with live calls to `agent_1_session_news.run_agent_1`, `advanced_desk_engine.get_safety_state`, `validate_calendar_strict`, `detect_market_regime`, and `BiquoteSource`.
5. **Strict RBAC & Tool Schema Validation (`ai_lab/tool_registry.py`):** Enforces per-agent allowlists, strict type/range/enum/no-extra-key checks, and sandbox boundary protection preventing writes outside `ai_lab/sandbox_patches/`.
