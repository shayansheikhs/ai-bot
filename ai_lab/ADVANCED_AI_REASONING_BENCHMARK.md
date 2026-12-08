# Advanced 100-Task AI Reasoning, Deterministic Tool Grounding & Abstention Benchmark

**Generated (UTC):** `2026-12-04T21:47:00Z`  
**Scripts & Grounded Outputs:**
- [deterministic_math_tools.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/deterministic_math_tools.py)
- [tool_registry.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/tool_registry.py)
- [advanced_ai_benchmark_100.py](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/advanced_ai_benchmark_100.py)
- [advanced_ai_benchmark_100.json](file:///c:/Users/shayan.shaikh/Downloads/gold-fix-fixed/ai_lab/logs/advanced_ai_benchmark_100.json)

---

## 1. Benchmark Design & Strict Anti-Hacking Scoring Policy

1. **100 Independently Scored Deterministic Tasks (10 Domains × 10 Tasks):** Market Structure, Liquidity Analysis, Risk Mathematics, Entry Timing, Trading Statistics, Software Debugging, Contradiction Detection, Tool Selection, Evidence Grounding, and Hallucination Detection / Abstention.
2. **Honest Resolution Attribution:** Every Hybrid outcome explicitly logs `resolved_by` in `{DETERMINISTIC_TOOL, LLM, LLM_OVERRIDDEN_BY_VERIFIER, VERIFIER_ABSTAIN}` so improvements achieved by Python deterministic math/rules are **never** falsely credited to raw LLM intelligence.
3. **Abstention Scoring:** `ABSTAINED` is counted as `CORRECT` **only** on the `5` insufficient-evidence tasks (`closed_trades < 30`) whose ground truth IS `ABSTAIN_INSUFFICIENT_EVIDENCE`; on all other tasks, abstaining counts strictly against accuracy rather than pretending to pass.

---

## 2. Multi-Model & Hybrid Quantitative Benchmark Results (CPU-Only Xeon)

| System / Configuration | Scope (`N`) | Accuracy | Wrong / Hallucination Rate | Abstention Rate (Insufficient Gate Acc) | Avg Speed (`tok/s`) | P50 / P95 / P99 Latency (ms) | Attribution / Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| **`qwen2.5:1.5b` (RAW)** | **`100` (Full)** | `52.0%` (`52/100`) | `48.0%` | `0.0%` (`20.0%`) | **`16.46`** | `12,476.8 / 16,430.9 / 17,517.5` | `0%` math, `10%` stats, `40%` structure |
| **`gemma2:2b` (RAW Challenger)** | `30` *(Stratified 3/domain)* | `46.67%` (`14/30`) | `53.33%` | `0.0%` (`0.0%`) | `10.02` | `15,109.4 / 24,764.7 / 25,711.6` | Slower & weaker than `qwen2.5:1.5b` (`0%` abstention) |
| **`qwen2.5:3b` (RAW Higher-Cap)** | `20` *(Stratified 2/domain)* | `55.0%` (`11/20`) | `45.0%` | `0.0%` (`100.0%`) | `8.91` | `17,481.0 / 20,332.6 / 21,196.7` | Still `0%` on risk math, stats, structure without tools |
| **`HYBRID Phase 4 Agent`** (`qwen2.5:1.5b` + Tools + Verifier + Gate) | **`100` (Full)** | **`96.0%`** (`96/100`) | **`3.0%`** (`3/100`) | `1.0%` (**`100.0%`**) | `—` | `0.0 / 58.3 / 106.7` *(verifier+tools)* | **`llm_only_domains = 86.7%`** (`30` det tools, `21` verifier overrides, `45/48` pure LLM) |

### Domain-by-Domain Accuracy Breakdown (`qwen2.5:1.5b` RAW vs `HYBRID`)
| Domain (`10` Tasks Each) | `qwen2.5:1.5b` RAW | `gemma2:2b` (`N=3`) | `qwen2.5:3b` (`N=2`) | `HYBRID` (`N=10`) | Primary Failure / Safeguard Mode |
|---|---:|---:|---:|---:|---|
| Market Structure | `40.0%` | `0.0%` | `0.0%` | **`100.0%`** | Deterministic `RVOL < 1.0` / `H1` verifier caught LLM errors |
| Liquidity Analysis | `50.0%` | `66.7%` | `50.0%` | **`100.0%`** | Verifier checked `wick < prev_lo < close` |
| Risk Mathematics | **`0.0%`** | **`0.0%`** | **`0.0%`** | **`100.0%`** | Routed strictly to `calc_position_risk_and_rr` tool |
| Entry Timing | `50.0%` | `33.3%` | `50.0%` | **`100.0%`** | Verifier checked `ask_low <= limit` |
| Trading Statistics | **`10.0%`** | `33.3%` | **`0.0%`** | **`100.0%`** | Routed strictly to `calc_profit_factor_and_expectancy` tool |
| Software Debugging *(LLM-only)* | `80.0%` | `100.0%` | `100.0%` | `80.0%` | Unverified code pattern recognition (`2` LLM misses left unmasked) |
| Contradiction Detection | `50.0%` | `66.7%` | `50.0%` | **`100.0%`** | Deterministic threshold check caught PF<1/NetR<0 slips |
| Tool Selection *(LLM-only)* | `80.0%` | `66.7%` | `100.0%` | `80.0%` | `1` wrong tool + `1` clean `VERIFIER_ABSTAIN` |
| Evidence Grounding *(LLM-only)* | **`100.0%`** | **`100.0%`** | **`100.0%`** | **`100.0%`** | Exact schema extraction from verified tool JSON |
| Hallucination & Abstention | `60.0%` | `0.0%` | `100.0%` | **`100.0%`** | `check_evidence_sufficiency` + `verify_sl_tp_geometry` |

---

## 3. Model Selection Policy (Grounded Strictly in Benchmarks)

1. **Routine Async Model (`qwen2.5:1.5b`):** Highest throughput (`16.46 tok/s`), best raw score among `<2B` models (`52.0%`), lowest RAM (`~986 MB`), `0` timeouts. Rejected `gemma2:2b` (`46.67%`, `10.02 tok/s`, `0%` abstention) and rejected `qwen2.5:3b` for live loops (`8.91 tok/s`, `+1.45 GB` RAM, `P50 = 17.48s`).
2. **Hard Control Constraint Preserved:** Because **ALL raw quantized CPU models fail `45%–53%` of tasks** (and score `0%` on risk math without tools), no raw LLM may ever alter production `SCALPER_ONLY` entries or emit unverified numeric calculations — deterministic tools (`deterministic_math_tools.py`) and explicit abstention (`check_evidence_sufficiency`) are mandatory.
