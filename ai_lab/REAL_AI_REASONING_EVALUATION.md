# Real Autonomous AI Reasoning Evaluation (`qwen2.5:0.5b` vs `1.5b` vs `3b`)

**Evaluated UTC:** `2026-12-04T17:04:04Z` (`ai_lab/eval_ai_reasoning.py` -> `ai_lab/logs/real_ai_reasoning_eval.json`)
**Test Design:** 6 real trading, quantitative, software debugging, contradiction detection, and grounded tool-recall problems (NOT JSON syntax formatting checks).

---

## 1. Honest Per-Model Benchmark Comparison (CPU-Only Ollama)

| Metric | `qwen2.5:0.5b` | **`qwen2.5:1.5b` (Routine Worker)** | `qwen2.5:3b` (Deep Research) |
|---|---:|---:|---:|
| **Overall Reasoning Pass Rate (`6` tasks)** | `2 / 6` (**33.3%**) | **`3 / 6` (50.0%)** | **`3 / 6` (50.0%)** |
| **Hallucination / Unsupported Claim Rate** | `50.0%` | `50.0%` | **`33.3%`** |
| **Tool Selection Accuracy** | `1 / 1` | `1 / 1` | `1 / 1` |
| **Grounded Numeric Tool Recall (`Task 4`)** | `FAIL` (invented `file_path` arg) | `FAIL` (invented `file` arg) | **`PASS`** (`28,924 rows` exact) |
| **Risk / Friction Math (`Task 1`)** | `FAIL` | `FAIL` | `FAIL` |
| **Structure Diagnosis (`Task 2`)** | `FAIL` | **`PASS`** | `FAIL` |
| **Contradiction Detection (`Task 3`)** | **`PASS`** | **`PASS`** | **`PASS`** |
| **Software Bug Root Cause (`Task 5`)** | `FAIL` | `FAIL` | `FAIL` |
| **SL Geometry Grounding (`Task 6`)** | **`PASS`** | **`PASS`** | **`PASS`** |
| **Avg Multi-Task Response Latency** | `17,949.5 ms` | **`17,193.6 ms`** | `45,764.8 ms` |
| **Host RAM Delta When Loaded** | Baseline loaded | Baseline loaded | **`+1,449.7 MB`** |

---

## 2. Critical Engineering Findings & Guardrails

1. **Lightweight Local CPU Models Hallucinate Frequently Without Deterministic Verification:**
   - All 3 small CPU models (`0.5B`–`3B`) scored `33%–50%` on multi-step quantitative math (`Task 1`) and subtle Python conditional attribution bugs (`Task 5`), and both `0.5b` and `1.5b` failed grounded tool-argument recall on `Task 4` while `3b` passed (`28,924 rows`).
   - Meanwhile, **`qwen2.5:3b` took `45.76 s` avg (`86.8 s` on multi-turn tool calls)** on `Intel Xeon E5-1620 v3` 4c/8t CPU and timed out under `90 s` multi-turn SL loops!
2. **Enforced Routing & Independence Discipline:**
   - **Deterministic calculations own all math, risk, spread, and geometry checks.**
   - **`qwen2.5:1.5b`** runs routine fast-turn asynchronous advisory/triage (`~17 s`).
   - **`qwen2.5:3b`** runs only offline/async deep single-turn research (`timeout >= 180 s`, unloaded after use when RAM tight).
   - **Multiple prompts sent to the same local model are NEVER treated as independent confirmation.** Every LLM output passes `adversarial_analyzer.verify_ai_claim_against_facts(...)`.
