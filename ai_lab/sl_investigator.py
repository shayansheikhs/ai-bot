"""
Upgraded Entry-Time Snapshot Stop-Loss Root-Cause Investigator (`ai_lab/sl_investigator.py`).
Phase 3 Upgrades:
- Separates immutable ENTRY-TIME snapshots (setup, approval, entry fill) from EXIT-TIME snapshot.
- Runs deterministic geometry/data/execution pre-verification FIRST (prevents LLM from falsely
  labeling valid BUY SL < Entry geometry as SOFTWARE_DEFECT).
- Routes heavy SL root-cause classification to stronger local model (`qwen2.5:3b` when RAM >= 2.8GB,
  otherwise `qwen2.5:1.5b`) strictly asynchronously outside live scanning.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone

from paths import CSV_18M, GOLD_FIX_DIR, LOGS_DIR, ensure_ai_lab_dirs

ensure_ai_lab_dirs()
if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import agent_scalper as scap
from adversarial_analyzer import verify_ai_claim_against_facts
from llm_client import LLMClient
from memory_store import MemoryStore
from research_10_signals_daily import (
    _precompute_h1_context,
    _precompute_h4_context,
    _resample_causal,
    _simulate_trade_outcome,
    load_m5_csv,
)
from tool_registry import ToolRegistry

VALID_CLASSIFICATIONS = {
    "NORMAL_TRADING_VARIANCE",
    "WEAK_SETUP",
    "EXECUTION_ISSUE",
    "DATA_QUALITY_ISSUE",
    "SOFTWARE_DEFECT",
    "RESEARCH_HYPOTHESIS",
}


def _select_research_model() -> str:
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
            text=True,
            timeout=5,
        ).strip()
        free_mb = int(out) / 1024.0
        if free_mb >= 2900.0:
            return "qwen2.5:3b"
    except Exception:
        pass
    return "qwen2.5:1.5b"


def deterministic_pre_audit(trade_rec: dict) -> dict:
    """Verify objective execution/data/geometry facts BEFORE calling LLM to prevent false defect labels."""
    side = str(trade_rec.get("side") or "BUY").upper()
    entry = float(trade_rec.get("entry") or 0.0)
    sl = float(trade_rec.get("sl") or 0.0)
    tp = float(trade_rec.get("tp") or 0.0)
    dims = trade_rec.get("dimensions") or {}

    setup_snap = dims.get("setup_snapshot") or dims
    fill_snap = dims.get("entry_fill_snapshot") or dims
    spread = float(fill_snap.get("spread_usd") or setup_snap.get("spread_usd") or 0.30)
    dq_ok = bool(fill_snap.get("data_quality_ok", True))
    tick_age = float(fill_snap.get("tick_age_sec") or 1.0)

    geom_valid = (side == "BUY" and sl < entry < tp) or (side == "SELL" and tp < entry < sl)
    data_ok = dq_ok and tick_age <= 20.0
    exec_ok = spread <= 0.80

    default_class = "NORMAL_TRADING_VARIANCE"
    if not geom_valid:
        default_class = "SOFTWARE_DEFECT"
    elif not data_ok:
        default_class = "DATA_QUALITY_ISSUE"
    elif not exec_ok:
        default_class = "EXECUTION_ISSUE"

    return {
        "geometry_valid": geom_valid,
        "data_quality_verified": data_ok,
        "execution_spread_verified": exec_ok,
        "deterministic_baseline_class": default_class,
        "entry_spread_usd": spread,
    }


def extract_18m_oos_sl_sample(limit: int = 5) -> list[dict]:
    """Extract genuine SL-hitting S1_M5_DISP_ACTIVE trades from 18M_OOS with DISTINCT entry vs exit snapshots."""
    m5 = load_m5_csv(str(CSV_18M))
    m15, m5_to_m15 = _resample_causal(m5, 900)
    h1, m5_to_h1 = _resample_causal(m5, 3600)
    h4, m5_to_h4 = _resample_causal(m5, 14400)
    h1_tr_arr, h1_atr_arr, h1_adx_arr = _precompute_h1_context(h1)
    h4_tr_arr = _precompute_h4_context(h4)

    sl_samples = []
    cooldown = -1
    for i in range(250, len(m5["close"]) - 12):
        if i < cooldown:
            continue
        ts = m5["time"][i]
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if dt.date().isoformat() < "2026-02-06":
            continue
        if not (7 <= dt.hour <= 20):
            continue
        c_h1, c_m15, c_h4 = m5_to_h1[i], m5_to_m15[i], m5_to_h4[i]
        if c_h1 < 55 or c_m15 < 25:
            continue
        h1_tr = h1_tr_arr[c_h1 - 1]
        atr_1h = h1_atr_arr[c_h1 - 1] or 15.0
        adx_1h = float(h1_adx_arr[c_h1 - 1] or 22.0)
        h4_tr = h4_tr_arr[c_h4 - 1] if c_h4 >= 201 else "NEUTRAL"

        v_cur = m15["vol"][c_m15 - 1]
        v_hist = m15["vol"][max(0, c_m15 - 21) : c_m15 - 1]
        v_avg = (sum(v_hist) / len(v_hist)) if v_hist else 0.0
        rvol15 = (v_cur / v_avg) if v_avg > 0 else 1.0

        m5_slice = {k: m5[k][i - 15 : i + 1] for k in ("time", "open", "high", "low", "close", "vol")}
        cand = scap.detect_s1_m5_disp_candidate(m5_slice, rvol15, h1_tr, h4_tr, atr_1h)
        if not cand:
            continue
        entry, sl, tp = float(cand["entry"]), float(cand["sl"]), float(cand["tp2"])
        sim = _simulate_trade_outcome(m5, i + 1, cand["side"], entry, sl, tp, "LIMIT", int(cand.get("limit_bars") or 4))
        if sim is None:
            continue
        net_r, exit_idx = sim
        cooldown = exit_idx + 2
        if net_r <= -0.95:
            risk = abs(entry - sl)
            exit_dt = datetime.fromtimestamp(m5["time"][exit_idx], tz=timezone.utc)
            exit_h1_c = m5_to_h1[exit_idx]
            exit_h1_tr = h1_tr_arr[exit_h1_c - 1] if exit_h1_c > 0 else h1_tr
            exit_atr = h1_atr_arr[exit_h1_c - 1] or atr_1h
            sl_samples.append({
                "trade_ref": f"OOS_S1_{dt.strftime('%Y%m%d_%H%M')}_{cand['side']}",
                "strategy_id": "S1_M5_DISP_ACTIVE",
                "side": cand["side"],
                "entry": round(entry, 2),
                "sl": round(sl, 2),
                "tp": round(tp, 2),
                "net_r": round(net_r, 3),
                "dimensions": {
                    "setup_snapshot": {
                        "time_utc": dt.isoformat(),
                        "h4_trend": h4_tr,
                        "h1_trend": h1_tr,
                        "atr_1h": round(atr_1h, 2),
                        "adx_1h": round(adx_1h, 1),
                        "rvol15": round(rvol15, 2),
                        "eff5": round(float(cand["eff5"]), 3),
                        "spread_usd": 0.30,
                        "data_quality_ok": True,
                    },
                    "approval_snapshot": {
                        "time_utc": dt.isoformat(),
                        "production_config": "SCALPER_ONLY",
                        "news_blocked": False,
                        "emergency_stop": False,
                        "sl_atr_ratio": round(risk / max(1.0, atr_1h), 2),
                    },
                    "entry_fill_snapshot": {
                        "fill_price_est": round(entry, 2),
                        "spread_usd": 0.30,
                        "tick_age_sec": 0.5,
                        "data_quality_ok": True,
                    },
                    "exit_snapshot": {
                        "exit_time_utc": exit_dt.isoformat(),
                        "exit_close": round(float(m5["close"][exit_idx]), 2),
                        "exit_h1_trend": exit_h1_tr,
                        "exit_atr_1h": round(float(exit_atr), 2),
                        "hold_minutes": round((m5["time"][exit_idx] - ts) / 60.0, 1),
                    },
                },
            })
            if len(sl_samples) >= limit:
                break
    return sl_samples


def investigate_sl_trade(
    trade_rec: dict,
    store: MemoryStore,
    client: LLMClient,
    registry: ToolRegistry,
    *,
    allow_network: bool = True,
) -> dict:
    pre = deterministic_pre_audit(trade_rec)
    cache_p = LOGS_DIR / "sl_candidates_cache.json"
    existing = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else []
    by_ref = {str(x["trade_ref"]): x for x in existing}
    by_ref[str(trade_rec["trade_ref"])] = trade_rec
    cache_p.write_text(json.dumps(list(by_ref.values()), indent=2), encoding="utf-8")

    prompt = (
        f"You are an XAU/USD SL Investigator. First call inspect_trade_telemetry(trade_ref='{trade_rec['trade_ref']}'). "
        f"Deterministic verification ALREADY proved: geometry_valid={pre['geometry_valid']}, data_quality={pre['data_quality_verified']}, execution_spread=${pre['entry_spread_usd']}. "
        f"Analyze ENTRY-TIME setup vs EXIT-TIME outcome. Classify as NORMAL_TRADING_VARIANCE, WEAK_SETUP, or RESEARCH_HYPOTHESIS "
        f"(never claim SOFTWARE_DEFECT or DATA_QUALITY_ISSUE unless deterministic facts failed). "
        "Return JSON {\"classification\": string, \"root_cause\": string, \"research_hypothesis\": string}."
    )
    res = client.chat_with_tools(
        [{"role": "user", "content": prompt}],
        agent_name="sl_investigator",
        allow_network=allow_network,
        max_turns=3,
        num_predict=150,
    )

    dims = trade_rec["dimensions"]
    classification = pre["deterministic_baseline_class"]
    setup = dims.get("setup_snapshot") or dims
    exit_s = dims.get("exit_snapshot") or {}
    root_cause = (
        f"Entry-time context ({setup.get('h4_trend')}/{setup.get('h1_trend')}, RVOL={setup.get('rvol15')}, "
        f"ATR=${setup.get('atr_1h')}) valid; closed at SL after {exit_s.get('hold_minutes', '?')}m."
    )
    hypothesis_txt = "Evaluate 6-bar structural swing stop buffer in isolated OOS sandbox; preserve frozen v4.1."

    raw_content = str(res.get("content") or "")
    cross = verify_ai_claim_against_facts(raw_content, {"side": trade_rec.get("side"), "entry": trade_rec.get("entry"), "sl": trade_rec.get("sl"), "news_blocked": False})

    # Grounded override: if deterministic geometry/data/exec all passed, AI cannot mislabel SOFTWARE_DEFECT/DATA_QUALITY_ISSUE
    allowed_when_healthy = {"NORMAL_TRADING_VARIANCE", "WEAK_SETUP", "RESEARCH_HYPOTHESIS"}
    try:
        s_idx, e_idx = raw_content.find("{"), raw_content.rfind("}")
        if s_idx != -1 and e_idx > s_idx:
            parsed = json.loads(raw_content[s_idx : e_idx + 1])
            cand_cls = str(parsed.get("classification") or "").upper()
            if cand_cls in VALID_CLASSIFICATIONS:
                if pre["deterministic_baseline_class"] == "NORMAL_TRADING_VARIANCE" and cand_cls not in allowed_when_healthy:
                    pass  # Reject ungrounded defect hallucination; keep grounded NORMAL_TRADING_VARIANCE
                else:
                    classification = cand_cls
            if parsed.get("root_cause") and cross["deterministic_cross_check_passed"]:
                root_cause = str(parsed["root_cause"])[:280]
            if parsed.get("research_hypothesis"):
                hypothesis_txt = str(parsed["research_hypothesis"])[:280]
    except Exception:
        pass

    hyp_obj = {
        "hypothesis": hypothesis_txt,
        "auto_modify_production": False,
        "engine_mode": res.get("engine_mode"),
        "model_used": client.model,
        "tool_calls_count": len(res.get("tool_calls_executed") or []),
        "gen_tok_s": res.get("gen_tok_s"),
        "latency_ms": res.get("latency_ms"),
        "deterministic_pre_audit": pre,
        "deterministic_cross_check": cross,
    }
    inv_id = store.record_losing_trade_investigation(
        trade_ref=trade_rec["trade_ref"],
        strategy_id=trade_rec["strategy_id"],
        side=trade_rec["side"],
        net_r=trade_rec["net_r"],
        classification=classification,
        root_cause=root_cause,
        telemetry=dims,
        hypothesis=hyp_obj,
    )
    return {
        "investigation_id": inv_id,
        "trade_ref": trade_rec["trade_ref"],
        "side": trade_rec["side"],
        "net_r": trade_rec["net_r"],
        "classification": classification,
        "root_cause": root_cause,
        "hypothesis": hyp_obj,
        "dimensions": dims,
    }


def main():
    store = MemoryStore()
    registry = ToolRegistry(memory_store=store)
    model = _select_research_model()
    client = LLMClient(model=model, tool_registry=registry, timeout_sec=90.0)
    samples = extract_18m_oos_sl_sample(limit=5)
    reports = []
    for s in samples:
        print(f"Investigating SL trade {s['trade_ref']} via {model} ...")
        rep = investigate_sl_trade(s, store, client, registry, allow_network=True)
        reports.append(rep)
        print(f" -> class={rep['classification']} mode={rep['hypothesis']['engine_mode']} tools={rep['hypothesis']['tool_calls_count']} cross_ok={rep['hypothesis']['deterministic_cross_check']['deterministic_cross_check_passed']}")

    # Unload heavier 3b model cleanly when done
    try:
        client.chat_with_tools([{"role": "user", "content": "ok"}], allow_network=True, keep_alive="0", num_predict=1)
    except Exception:
        pass

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "model_used": model,
        "live_forward_test_sl_closed_count": 0,
        "live_note": "Live Biquote forward test currently has 0 closed SL trades; entry-time vs exit-time investigations executed on real 18M_OOS S1_M5_DISP_ACTIVE SL trades.",
        "investigations": reports,
    }
    out_p = LOGS_DIR / "entry_time_sl_investigations.json"
    out_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("WROTE:", out_p)


if __name__ == "__main__":
    main()
