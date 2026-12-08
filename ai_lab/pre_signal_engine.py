"""
Upgraded Deep Pre-Signal Intelligence Engine (`ai_lab/pre_signal_engine.py`).
Prepares chronological BUY and SELL setup dossiers asynchronously BEFORE trigger occurs:
- Persistent setup_id & market_snapshot_fingerprint (SHA-256 of candle time, H1/H4, regime,
  news blackout, data quality, spread bucket, emergency stop, production config).
- Strict cache invalidation whenever structure, candle, news, data quality, spread jump,
  risk/emergency state, or strategy eligibility changes (NEVER reuses stale cache near price).
- Explicitly separates preliminary_readiness_score (0..1) from win_probability_estimate (None).
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from llm_client import LLMClient
from memory_store import MemoryStore


def compute_snapshot_fingerprint(ctx: dict) -> str:
    m5_times = (ctx.get("m5") or {}).get("time") or []
    last_m5_bar = int(m5_times[-1]) if m5_times else 0
    spread_bucket = round(float(ctx.get("spread") or 0.30), 1)
    core = {
        "m5_bar_time": last_m5_bar,
        "h1_trend": str(ctx.get("h1_trend") or "NEUTRAL"),
        "h4_trend": str(ctx.get("h4_trend") or "NEUTRAL"),
        "market_regime": str(ctx.get("market_regime") or "UNKNOWN"),
        "news_blocked": bool(ctx.get("news_blocked", False)),
        "data_quality_ok": bool(ctx.get("data_quality_ok", False)),
        "emergency_stop": bool(ctx.get("emergency_stop", False)),
        "production_config": str(ctx.get("production_config") or "SCALPER_ONLY"),
        "is_active_session": bool(ctx.get("is_active_session", False)),
        "spread_bucket": spread_bucket,
    }
    raw = json.dumps(core, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class PreSignalEngine:
    def __init__(self, store: MemoryStore | None = None, llm_client: LLMClient | None = None, ttl_sec: int = 180):
        self.store = store
        self.llm_client = llm_client
        self.ttl_sec = int(ttl_sec)
        self._lock = threading.Lock()
        self._cached_dossiers: dict[str, dict] = {}
        self._bg_busy = False
        self.last_async_enrichment_ms: float = 0.0

    def compute_upcoming_setups(self, ctx: dict) -> list[dict]:
        """Fast deterministic chronological preparation of BUY and SELL setups (< 5ms)."""
        t0 = time.perf_counter()
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=self.ttl_sec)

        m5 = ctx.get("m5") or {}
        closes = m5.get("close") or []
        highs = m5.get("high") or []
        lows = m5.get("low") or []
        m5_times = m5.get("time") or []
        if len(closes) < 10:
            return []

        live_price = float(ctx.get("mid") or closes[-1])
        atr_1h = max(4.0, float(ctx.get("atr_1h") or 15.0))
        adx_1h = float(ctx.get("adx_1h") or 20.0)
        h1_trend = str(ctx.get("h1_trend") or "NEUTRAL")
        h4_trend = str(ctx.get("h4_trend") or "NEUTRAL")
        rvol15 = float(ctx.get("rvol15") or 0.0)
        spread = float(ctx.get("spread") if ctx.get("spread") is not None else 0.30)
        news_blocked = bool(ctx.get("news_blocked", False))
        emergency_stop = bool(ctx.get("emergency_stop", False))
        dq_ok = bool(ctx.get("data_quality_ok", True))
        active_sess = bool(ctx.get("is_active_session", False))
        prod_cfg = str(ctx.get("production_config") or "SCALPER_ONLY")

        fp = compute_snapshot_fingerprint(ctx)
        breakout_hi = max(float(x) for x in highs[-6:])
        breakout_lo = min(float(x) for x in lows[-6:])
        swing_lo = min(float(x) for x in lows[-12:])
        swing_hi = max(float(x) for x in highs[-12:])
        sl_est = max(2.50, round(0.45 * atr_1h, 2))
        tp_est_dist = round(1.8 * sl_est, 2)
        last_m5_bar = int(m5_times[-1]) if m5_times else 0

        setups = []
        for side in ("BUY", "SELL"):
            trigger_px = breakout_hi if side == "BUY" else breakout_lo
            structural_invalid_px = round(swing_lo - 0.50, 2) if side == "BUY" else round(swing_hi + 0.50, 2)
            dist_to_trigger = abs(trigger_px - live_price)
            prox_score = max(0.0, 1.0 - (dist_to_trigger / max(1.0, 0.5 * atr_1h)))
            mtf_align = (
                (side == "BUY" and (h4_trend == "BULL" or (h4_trend == "NEUTRAL" and h1_trend == "BULL")))
                or (side == "SELL" and (h4_trend == "BEAR" or (h4_trend == "NEUTRAL" and h1_trend == "BEAR")))
            )
            rvol_score = min(1.0, rvol15 / 1.2)
            safety_ok = (not news_blocked) and (not emergency_stop) and dq_ok and (spread <= 0.80)

            readiness = (0.40 * prox_score) + (0.30 * (1.0 if mtf_align else 0.15)) + (0.20 * rvol_score) + (0.10 * (1.0 if active_sess else 0.2))
            if not safety_ok:
                readiness *= 0.25
            readiness = round(min(1.0, max(0.0, readiness)), 3)

            bull_case = f"H1={h1_trend}, H4={h4_trend}, price ${live_price:.2f} vs 6-bar high ${breakout_hi:.2f}, RVOL15={rvol15:.2f}x"
            bear_case = f"Sweep/fade risk near ${swing_hi:.2f}/${swing_lo:.2f}; news={news_blocked}, spread=${spread:.2f}, 4H EMA200 {'ready' if ctx.get('h4_bars', 0) >= 200 else 'warming'}"
            independent_counter = (
                f"RVOL15 {rvol15:.2f}x < 1.0x volume expansion lacking."
                if rvol15 < 1.0
                else (f"Counter-MTF setup ({side} vs H4={h4_trend}/H1={h1_trend})." if not mtf_align else f"Spread cost (${spread:.2f}) + stop noise risk vs ATR1H=${atr_1h:.2f}.")
            )

            false_break_risk = "LOW"
            if rvol15 < 0.85:
                false_break_risk = "HIGH_LOW_RVOL"
            elif not mtf_align:
                false_break_risk = "ELEVATED_COUNTER_TREND"

            sl_px = round(trigger_px - sl_est, 2) if side == "BUY" else round(trigger_px + sl_est, 2)
            tp_px = round(trigger_px + tp_est_dist, 2) if side == "BUY" else round(trigger_px - tp_est_dist, 2)
            cached_adv = self.get_fresh_setup_evidence(side, ctx)
            setup_id = f"stp_{last_m5_bar}_{side}_{uuid.uuid4().hex[:8]}"

            agent_findings = {
                "regime": str(ctx.get("market_regime") or "UNKNOWN"),
                "mtf_structure": {"h4": h4_trend, "h1": h1_trend, "aligned": mtf_align},
                "liquidity_rvol": rvol15,
                "execution": {"spread": spread, "data_quality_ok": dq_ok},
                "risk": {"emergency_stop": emergency_stop, "news_blocked": news_blocked, "strategy_eligible": prod_cfg == "SCALPER_ONLY"},
            }

            dossier = {
                "setup_id": setup_id,
                "side": side,
                "strategy_id": "S1_M5_DISP_ACTIVE",
                "snapshot_fingerprint": fp,
                "m5_bar_time": last_m5_bar,
                "created_utc": now.isoformat(),
                "expires_utc": expires.isoformat(),
                "evidence_age_sec": 0.0,
                "ref_price": round(live_price, 3),
                "structural_invalidation_price": structural_invalid_px,
                "invalidation_move_usd": round(0.35 * atr_1h, 2),
                "trigger_price": round(trigger_px, 3),
                "dist_to_trigger_usd": round(dist_to_trigger, 3),
                "sl_preview": sl_px,
                "tp_preview": tp_px,
                "preliminary_readiness_score": readiness,
                "readiness_score": readiness,  # UI backward compatibility alias
                "win_probability_estimate": None,
                "win_probability_note": "PRELIMINARY_READINESS_NOT_WIN_PROBABILITY",
                "agent_findings": agent_findings,
                "bull_case": bull_case,
                "bear_case": bear_case,
                "independent_counterargument": independent_counter,
                "final_deterministic_confirmation": bool(safety_ok and mtf_align and rvol15 >= 1.0 and readiness >= 0.65),
                "mtf_aligned": mtf_align,
                "h4_trend": h4_trend,
                "h1_trend": h1_trend,
                "atr_1h": round(atr_1h, 2),
                "adx_1h": round(adx_1h, 2),
                "rvol15": round(rvol15, 3),
                "spread_usd": spread,
                "false_breakout_risk": false_break_risk,
                "safety_ok": safety_ok,
                "status": "WATCHING" if (readiness >= 0.45 and safety_ok) else "STANDBY",
                "det_prep_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "llm_advisory": cached_adv,
            }
            setups.append(dossier)

            if self.store is not None:
                self.store.invalidate_expired_setups(now.isoformat())
                self.store.upsert_upcoming_setup(
                    expires_utc=expires.isoformat(),
                    side=side,
                    strategy_id="S1_M5_DISP_ACTIVE",
                    readiness_score=readiness,
                    status=dossier["status"],
                    trigger_price=dossier["trigger_price"],
                    sl_preview=sl_px,
                    tp_preview=tp_px,
                    analysis=dossier,
                )

        return setups

    def get_fresh_setup_evidence(self, side: str, ctx: dict) -> dict | None:
        """
        Strict multi-condition cache validation: invalidates immediately whenever ANY of
        candle identity, H1/H4 structure, regime, news, data quality, emergency stop,
        strategy eligibility, spread jump, structural invalidation breach, or TTL changes.
        NEVER reuses stale analysis solely because current price remained near ref_price.
        """
        now = datetime.now(timezone.utc)
        live_price = float(ctx.get("mid") or ((ctx.get("m5") or {}).get("close") or [0.0])[-1] or 0.0)
        atr_1h = max(4.0, float(ctx.get("atr_1h") or 15.0))
        cur_fp = compute_snapshot_fingerprint(ctx)
        cur_spread = float(ctx.get("spread") if ctx.get("spread") is not None else 0.30)

        with self._lock:
            entry = self._cached_dossiers.get(side)
            if not entry:
                return None
            # 1. TTL check
            if now > datetime.fromisoformat(entry["expires_utc"]):
                self._cached_dossiers.pop(side, None)
                return None
            # 2. Structural / candle / news / dq / risk / eligibility fingerprint check
            if entry.get("snapshot_fingerprint") != cur_fp:
                self._cached_dossiers.pop(side, None)
                return None
            # 3. Spread jump guard
            if cur_spread > 0.80 or (cur_spread - float(entry.get("spread_usd", cur_spread))) > 0.20:
                self._cached_dossiers.pop(side, None)
                return None
            # 4. Structural invalidation price breach check
            inv_px = entry.get("structural_invalidation_price")
            if inv_px is not None and live_price > 0:
                if (side == "BUY" and live_price <= float(inv_px)) or (side == "SELL" and live_price >= float(inv_px)):
                    self._cached_dossiers.pop(side, None)
                    return None
            # 5. Price drift check vs ATR
            if abs(live_price - float(entry["ref_price"])) > 0.35 * atr_1h:
                self._cached_dossiers.pop(side, None)
                return None

            out = dict(entry)
            out["evidence_age_sec"] = round((now - datetime.fromisoformat(entry["created_utc"])).total_seconds(), 2)
            return out

    # Preserve backward-compatible alias if any caller uses old signature
    def get_cached_advisory(self, side: str, live_price: float, atr_1h: float, ctx: dict | None = None) -> dict | None:
        if ctx is not None:
            return self.get_fresh_setup_evidence(side, ctx)
        with self._lock:
            entry = self._cached_dossiers.get(side)
            if not entry:
                return None
            if datetime.now(timezone.utc) > datetime.fromisoformat(entry["expires_utc"]):
                return None
            if abs(live_price - float(entry["ref_price"])) > 0.35 * atr_1h:
                return None
            return entry

    def schedule_async_enrichment(self, setup: dict, *, allow_network: bool = True) -> bool:
        """Non-blocking background Ollama enrichment (never runs on critical trigger path)."""
        if not self.llm_client or self._bg_busy:
            return False
        if float(setup.get("preliminary_readiness_score", 0.0)) < 0.50:
            return False

        self._bg_busy = True

        def _worker():
            t0 = time.perf_counter()
            try:
                prompt = (
                    f"Pre-signal XAU/USD {setup['side']} watch (setup_id={setup['setup_id']}): "
                    f"trigger={setup['trigger_price']}, inv={setup['structural_invalidation_price']}, "
                    f"H1={setup['h1_trend']}, H4={setup['h4_trend']}, RVOL={setup['rvol15']}, "
                    f"risk={setup['false_breakout_risk']}. Return JSON {{\"bull_note\": string, \"bear_note\": string, \"caution\": string}}."
                )
                res = self.llm_client.chat_with_tools(
                    [{"role": "user", "content": prompt}],
                    allow_network=allow_network,
                    fmt="json",
                    num_predict=90,
                )
                self.last_async_enrichment_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                advisory = {
                    "setup_id": setup["setup_id"],
                    "side": setup["side"],
                    "snapshot_fingerprint": setup["snapshot_fingerprint"],
                    "ref_price": setup["ref_price"],
                    "spread_usd": setup["spread_usd"],
                    "structural_invalidation_price": setup["structural_invalidation_price"],
                    "created_utc": datetime.now(timezone.utc).isoformat(),
                    "expires_utc": setup["expires_utc"],
                    "engine_mode": res.get("engine_mode"),
                    "gen_tok_s": res.get("gen_tok_s"),
                    "latency_ms": self.last_async_enrichment_ms,
                    "content": res.get("content", "")[:260],
                }
                with self._lock:
                    self._cached_dossiers[setup["side"]] = advisory
            finally:
                self._bg_busy = False

        threading.Thread(target=_worker, daemon=True).start()
        return True
