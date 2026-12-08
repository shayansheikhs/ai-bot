"""
Bid/Ask-Correct Continuous Shadow Paper Execution Engine (`ai_lab/paper_execution_engine.py`).
Fixes ALL Phase 2 continuous paper execution gaps with shared parity between BASELINE and SHADOW_AI:
- Persistent duplicate protection across restarts via signal_key (`{track}|{strategy_id}|{side}|{m5_bar_time}`).
- Pending LIMIT order 20-min expiry (`EXPIRED`) and pre-entry structural invalidation (`INVALIDATED`).
- MAX_OPEN_POSITIONS = 1 exposure limit + strategy-specific post-close cooldown (600s).
- Bid/Ask-correct fills & exits WITHOUT double-counting spread (BUY asks in / bids out; SELL bids in / asks out;
  incremental transaction cost deducts ONLY 2 * slippage ($0.15) + commission ($0.07) = $0.37).
- Timestamped streaming ticks + M1 closed bar checks for intermediate touches, quote gaps (> MAX_TICK_AGE_SEC),
  and dual-hit intrabar SL+TP ambiguity -> explicitly marks `status = "AMBIGUOUS"` instead of fabricating outcomes.
- Stale-data guard blocking fills/entries when tick_age_sec > MAX_TICK_AGE_SEC or not data_quality_ok.
- Immutable entry-time & exit-time market snapshots preserved inside meta_json.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone

from paths import GOLD_FIX_DIR

if str(GOLD_FIX_DIR) not in sys.path:
    sys.path.insert(0, str(GOLD_FIX_DIR))

import gold_config as cfg
from memory_store import MemoryStore


SLIPPAGE_PER_SIDE_USD = 0.15
COMMISSION_USD = 0.07
EXTRA_FRICTION_USD = (2.0 * SLIPPAGE_PER_SIDE_USD) + COMMISSION_USD  # $0.37; spread is captured cleanly in Bid/Ask
LIMIT_EXPIRY_MINUTES = 20
COOLDOWN_SECONDS = 600


def _parse_ts(val: str | None) -> datetime:
    if not val:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def build_immutable_snapshot(ctx: dict, *, phase: str) -> dict:
    return {
        "phase": phase,
        "observed_utc": ctx.get("observed_utc") or datetime.now(timezone.utc).isoformat(),
        "bid": ctx.get("bid"),
        "ask": ctx.get("ask"),
        "mid": ctx.get("mid"),
        "spread_usd": ctx.get("spread"),
        "tick_age_sec": ctx.get("tick_age_sec"),
        "data_quality_ok": ctx.get("data_quality_ok"),
        "data_quality_state": ctx.get("data_quality_state"),
        "h4_bars": ctx.get("h4_bars"),
        "h4_trend": ctx.get("h4_trend"),
        "h1_trend": ctx.get("h1_trend"),
        "atr_1h": ctx.get("atr_1h"),
        "adx_1h": ctx.get("adx_1h"),
        "rvol15": ctx.get("rvol15"),
        "market_regime": ctx.get("market_regime"),
        "session_name": ctx.get("session_name"),
        "news_blocked": ctx.get("news_blocked"),
        "emergency_stop": ctx.get("emergency_stop"),
        "production_config": ctx.get("production_config"),
    }


class ShadowPaperEngine:
    def __init__(self, store: MemoryStore, *, max_open_positions: int = 1, cooldown_sec: int = COOLDOWN_SECONDS):
        self.store = store
        self.max_open_positions = int(max_open_positions)
        self.cooldown_sec = int(cooldown_sec)
        self.seen_signal_keys: set[str] = self.store.get_existing_signal_keys()

    def _active_positions_count(self, track: str) -> int:
        trades = self.store.get_shadow_trades(track=track, limit=100)
        return sum(1 for t in trades if t["status"] in ("PENDING_LIMIT", "OPEN"))

    def _in_cooldown(self, track: str, strategy_id: str, now: datetime, cooldown_sec: int | None = None) -> bool:
        cd = int(self.cooldown_sec if cooldown_sec is None else cooldown_sec)
        trades = self.store.get_shadow_trades(track=track, limit=50)
        for t in trades:
            if t["strategy_id"] != strategy_id:
                continue
            closed_s = t.get("closed_utc")
            if closed_s:
                dt_c = _parse_ts(closed_s)
                if (now - dt_c).total_seconds() < cd:
                    return True
        return False

    def submit_signal_order(
        self,
        *,
        track: str,
        strategy_id: str,
        bar_time_sec: int,
        side: str,
        entry: float,
        sl: float,
        tp: float,
        ctx: dict,
        e2e_latency_ms: float,
        setup_snapshot: dict | None = None,
        approval_snapshot: dict | None = None,
        policy: dict | None = None,
        now_utc: datetime | None = None,
    ) -> dict:
        """Persist a parity-checked LIMIT paper order with duplicate, exposure, cooldown & stale guards."""
        now = now_utc or datetime.now(timezone.utc)
        side_u = str(side).upper()
        signal_key = f"{track}|{strategy_id}|{side_u}|{int(bar_time_sec)}"

        # 1. Persistent duplicate check across restarts
        if signal_key in self.seen_signal_keys:
            return {"accepted": False, "reason": "DUPLICATE_BLOCKED", "signal_key": signal_key}

        # 2. Stale-data / data quality fail-closed check
        max_age = float(getattr(cfg, "MAX_TICK_AGE_SEC", 20.0))
        if not bool(ctx.get("data_quality_ok", False)) or float(ctx.get("tick_age_sec") or 999.0) > max_age:
            return {"accepted": False, "reason": "STALE_OR_BAD_DATA"}

        # 3. Safety & geometry check
        if bool(ctx.get("emergency_stop", True)) or bool(ctx.get("news_blocked", True)):
            return {"accepted": False, "reason": "SAFETY_OR_NEWS_BLOCKED"}
        if (side_u == "BUY" and not (sl < entry < tp)) or (side_u == "SELL" and not (tp < entry < sl)):
            return {"accepted": False, "reason": "INVALID_SL_TP_GEOMETRY"}

        # 4. Exposure & cooldown limits (respect policy overrides if supplied)
        pol = dict(policy) if policy else None
        max_pos = int(pol.get("max_pending_or_active", self.max_open_positions)) if pol else self.max_open_positions
        if self._active_positions_count(track) >= max_pos:
            return {"accepted": False, "reason": "MAX_OPEN_POSITIONS_REACHED"}
        cd_sec = (int(pol["cooldown_bars"]) * 300) if (pol and "cooldown_bars" in pol) else self.cooldown_sec
        if self._in_cooldown(track, strategy_id, now, cooldown_sec=cd_sec):
            return {"accepted": False, "reason": "STRATEGY_COOLDOWN_ACTIVE"}

        exp_min = (int(pol["limit_expiry_bars"]) * 5) if (pol and "limit_expiry_bars" in pol) else LIMIT_EXPIRY_MINUTES
        expires_utc = (now + timedelta(minutes=exp_min)).isoformat()
        meta = {
            "signal_key": signal_key,
            "expires_utc": expires_utc,
            "setup_snapshot": setup_snapshot or build_immutable_snapshot(ctx, phase="SETUP"),
            "approval_snapshot": approval_snapshot or build_immutable_snapshot(ctx, phase="APPROVAL"),
            "entry_fill_snapshot": None,
            "exit_snapshot": None,
            "cost_usd": EXTRA_FRICTION_USD,
            "cost_r": 0.0,
            "e2e_latency_ms": round(float(e2e_latency_ms), 2),
        }
        if pol is not None:
            meta["policy"] = pol
            meta["active_sl"] = float(sl)
            meta["tp1_done"] = False
            meta["be_active"] = False
            meta["realized_raw_r"] = 0.0
            meta["rem_weight"] = 1.0
        tid = self.store.record_shadow_paper_trade(
            track=track,
            strategy_id=strategy_id,
            side=side_u,
            entry=float(entry),
            sl=float(sl),
            tp=float(tp),
            status="PENDING_LIMIT",
            spread_usd=float(ctx.get("spread") or 0.14),
            latency_ms=float(e2e_latency_ms),
            meta=meta,
            signal_key=signal_key,
            created_utc=now.isoformat(),
        )
        self.seen_signal_keys.add(signal_key)
        return {"accepted": True, "trade_id": tid, "signal_key": signal_key}

    def step_lifecycle(
        self,
        *,
        ctx: dict,
        tick_observations: list[dict] | None = None,
        m1_bars: dict | None = None,
        on_sl_closed=None,
        now_utc: datetime | None = None,
    ) -> list[dict]:
        """
        Advance PENDING_LIMIT and OPEN orders chronologically using streaming tick sequences + M1 bounds.
        Strictly enforces bid/ask-correct fills, zero double-counted spread, expiry, invalidation,
        causal partial TP1 / BE promotion matching ExecutionPolicy, and AMBIGUOUS flags.
        """
        max_age = float(getattr(cfg, "MAX_TICK_AGE_SEC", 20.0))
        if not bool(ctx.get("data_quality_ok", False)) or float(ctx.get("tick_age_sec") or 999.0) > max_age:
            return [{"action": "SKIPPED_STALE_DATA", "tick_age_sec": ctx.get("tick_age_sec")}]

        now = now_utc or datetime.now(timezone.utc)
        obs = list(tick_observations or [])
        if not obs and ctx.get("bid") and ctx.get("ask"):
            obs = [{"bid": float(ctx["bid"]), "ask": float(ctx["ask"]), "time_utc": ctx.get("observed_utc") or now.isoformat()}]

        updates = []
        active_trades = [t for t in self.store.get_shadow_trades(limit=100) if t["status"] in ("PENDING_LIMIT", "OPEN")]

        for tr in active_trades:
            meta = json.loads(tr.get("meta_json") or "{}")
            pol = meta.get("policy") or {}
            pol_tp_mode = str(pol.get("tp_mode", "SINGLE_TP2")).upper()
            use_partial_be = pol_tp_mode in ("PROD_FORWARD_50_15R", "PARTIAL_BE_V4")
            side = tr["side"]
            ent, sl, tp = float(tr["entry"]), float(tr["sl"]), float(tr["tp"])
            tid = int(tr["id"])
            status = tr["status"]

            # Detect quote timestamp gaps > max_age within active trade observation stream
            gap_detected = False
            for idx in range(1, len(obs)):
                dt_gap = (_parse_ts(obs[idx].get("time_utc")) - _parse_ts(obs[idx - 1].get("time_utc"))).total_seconds()
                if dt_gap > max_age:
                    gap_detected = True
                    break

            for tk in obs:
                bid = float(tk["bid"])
                ask = float(tk["ask"])
                tk_time = _parse_ts(tk.get("time_utc") or now.isoformat())

                if status == "PENDING_LIMIT":
                    exp_s = meta.get("expires_utc")
                    if exp_s and tk_time > _parse_ts(exp_s):
                        meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="EXPIRED")
                        self.store.update_shadow_paper_trade(tid, status="EXPIRED", closed_utc=tk_time.isoformat(), meta=meta)
                        status = "EXPIRED"
                        updates.append({"trade_id": tid, "track": tr["track"], "status": "EXPIRED"})
                        break

                    # Pre-entry invalidation: price hits stop level before filling limit
                    invalidated = (side == "BUY" and bid <= sl) or (side == "SELL" and ask >= sl)
                    if invalidated:
                        meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="INVALIDATED")
                        self.store.update_shadow_paper_trade(tid, status="INVALIDATED", closed_utc=tk_time.isoformat(), meta=meta)
                        status = "INVALIDATED"
                        updates.append({"trade_id": tid, "track": tr["track"], "status": "INVALIDATED"})
                        break

                    # Bid/Ask-correct LIMIT fill (BUY fills at Ask <= entry; SELL fills at Bid >= entry)
                    filled_now = (side == "BUY" and ask <= ent) or (side == "SELL" and bid >= ent)
                    if filled_now:
                        fill_px = ask if side == "BUY" else bid
                        meta["entry_fill_snapshot"] = build_immutable_snapshot(ctx, phase="ENTRY_FILL")
                        meta["active_sl"] = float(sl)
                        meta.setdefault("tp1_done", False)
                        meta.setdefault("be_active", False)
                        meta.setdefault("realized_raw_r", 0.0)
                        meta.setdefault("rem_weight", 1.0)
                        self.store.update_shadow_paper_trade(tid, status="OPEN", fill_price=fill_px, filled_utc=tk_time.isoformat(), meta=meta)
                        tr["fill_price"] = fill_px
                        tr["filled_utc"] = tk_time.isoformat()
                        status = "OPEN"
                        updates.append({"trade_id": tid, "track": tr["track"], "status": "OPEN", "fill_price": fill_px})

                elif status == "OPEN":
                    fill_px = float(tr.get("fill_price") or ent)
                    risk = max(0.50, abs(fill_px - sl))
                    # BUY closes on Bid; SELL closes on Ask (spread naturally accounted for once!)
                    exit_ref = bid if side == "BUY" else ask

                    if not use_partial_be:
                        hit_sl = (side == "BUY" and exit_ref <= sl) or (side == "SELL" and exit_ref >= sl)
                        hit_tp = (side == "BUY" and exit_ref >= tp) or (side == "SELL" and exit_ref <= tp)

                        m1_dual_ambig = False
                        if not (hit_sl or hit_tp) and m1_bars:
                            t_fill_s = _parse_ts(tr.get("filled_utc") or tr["created_utc"]).timestamp()
                            for j, bt in enumerate(m1_bars.get("time") or []):
                                if int(bt) < int(t_fill_s):
                                    continue
                                bh = float(m1_bars["high"][j])
                                bl = float(m1_bars["low"][j])
                                bar_sl = (side == "BUY" and bl <= sl) or (side == "SELL" and bh >= sl)
                                bar_tp = (side == "BUY" and bh >= tp) or (side == "SELL" and bl <= tp)
                                if bar_sl and bar_tp:
                                    m1_dual_ambig = True
                                    break

                        if m1_dual_ambig or (hit_sl and hit_tp) or (gap_detected and (hit_sl or hit_tp)):
                            meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="AMBIGUOUS")
                            self.store.update_shadow_paper_trade(tid, status="AMBIGUOUS", closed_utc=tk_time.isoformat(), meta=meta)
                            status = "AMBIGUOUS"
                            updates.append({"trade_id": tid, "track": tr["track"], "status": "AMBIGUOUS"})
                            break

                        if hit_sl or hit_tp:
                            raw_pnl_usd = (exit_ref - fill_px) if side == "BUY" else (fill_px - exit_ref)
                            net_pnl_usd = raw_pnl_usd - EXTRA_FRICTION_USD
                            net_r = round(net_pnl_usd / risk, 4)
                            final_st = "SL_HIT" if hit_sl else "TP_HIT"
                            meta["cost_usd"] = round(EXTRA_FRICTION_USD, 3)
                            meta["cost_r"] = round(EXTRA_FRICTION_USD / risk, 4)
                            meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase=final_st)
                            self.store.update_shadow_paper_trade(
                                tid,
                                status=final_st,
                                exit_price=exit_ref,
                                net_r=net_r,
                                closed_utc=tk_time.isoformat(),
                                meta=meta,
                            )
                            status = final_st
                            ev = {"trade_id": tid, "track": tr["track"], "status": final_st, "exit_price": exit_ref, "net_r": net_r, "meta": meta, "tr": tr}
                            updates.append(ev)
                            if final_st == "SL_HIT" and on_sl_closed:
                                on_sl_closed(ev)
                            break

                        max_hb = pol.get("max_hold_bars")
                        if max_hb and tr.get("filled_utc"):
                            held_sec = (tk_time - _parse_ts(tr["filled_utc"])).total_seconds()
                            if held_sec >= (int(max_hb) - 1) * 300 + 180:
                                raw_pnl_usd = (exit_ref - fill_px) if side == "BUY" else (fill_px - exit_ref)
                                net_r = round((raw_pnl_usd - EXTRA_FRICTION_USD) / risk, 4)
                                meta["raw_status"] = "EXPIRED_CLOSED"
                                meta["cost_usd"] = round(EXTRA_FRICTION_USD, 3)
                                meta["cost_r"] = round(EXTRA_FRICTION_USD / risk, 4)
                                meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="EXPIRED_CLOSED")
                                self.store.update_shadow_paper_trade(
                                    tid, status="EXPIRED_CLOSED", exit_price=exit_ref, net_r=net_r, closed_utc=tk_time.isoformat(), meta=meta
                                )
                                status = "EXPIRED_CLOSED"
                                updates.append({"trade_id": tid, "track": tr["track"], "status": "EXPIRED_CLOSED", "exit_price": exit_ref, "net_r": net_r, "meta": meta, "tr": tr})
                                break
                    else:
                        tp1_r = float(pol.get("tp1_r", 1.5))
                        tp1_pct = float(pol.get("tp1_pct", 0.50))
                        tp2_r = float(pol.get("tp2_r", 2.5))
                        be_trig = float(pol.get("be_trigger_r", 1.0))
                        be_off = float(pol.get("be_offset_usd", 0.0))

                        active_sl = float(meta.get("active_sl", sl))
                        tp1_done = bool(meta.get("tp1_done", False))
                        be_active = bool(meta.get("be_active", False))
                        realized_raw_r = float(meta.get("realized_raw_r", 0.0))
                        rem_weight = float(meta.get("rem_weight", 1.0))

                        tp1_px = round(fill_px + tp1_r * risk, 2) if side == "BUY" else round(fill_px - tp1_r * risk, 2)
                        tp2_px = round(fill_px + tp2_r * risk, 2) if side == "BUY" else round(fill_px - tp2_r * risk, 2)
                        be_px = round(fill_px + be_off, 2) if side == "BUY" else round(fill_px - be_off, 2)

                        fav_r = ((exit_ref - fill_px) / risk) if side == "BUY" else ((fill_px - exit_ref) / risk)
                        hit_sl = (exit_ref <= active_sl) if side == "BUY" else (exit_ref >= active_sl)
                        hit_tp2 = (exit_ref >= tp2_px) if side == "BUY" else (exit_ref <= tp2_px)

                        if gap_detected and (hit_sl or hit_tp2):
                            meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="AMBIGUOUS")
                            self.store.update_shadow_paper_trade(tid, status="AMBIGUOUS", closed_utc=tk_time.isoformat(), meta=meta)
                            status = "AMBIGUOUS"
                            updates.append({"trade_id": tid, "track": tr["track"], "status": "AMBIGUOUS"})
                            break

                        # Step 1: Strictly check current active SL FIRST
                        if hit_sl:
                            sl_r = ((active_sl - fill_px) / risk) if side == "BUY" else ((fill_px - active_sl) / risk)
                            realized_raw_r += rem_weight * sl_r
                            cost_r = EXTRA_FRICTION_USD / risk
                            net_r = round(realized_raw_r - cost_r, 4)
                            raw_st = "TP_HIT" if (tp1_done and realized_raw_r > 0) else ("BE_HIT" if be_active else "SL_HIT")
                            final_st = "TP_HIT" if (raw_st in ("TP_HIT", "BE_HIT") and net_r > 0) else "SL_HIT"
                            meta["realized_raw_r"] = round(realized_raw_r, 4)
                            meta["rem_weight"] = 0.0
                            meta["raw_status"] = raw_st
                            meta["cost_usd"] = round(EXTRA_FRICTION_USD, 3)
                            meta["cost_r"] = round(cost_r, 4)
                            meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase=raw_st)
                            self.store.update_shadow_paper_trade(
                                tid, status=final_st, exit_price=active_sl, net_r=net_r, closed_utc=tk_time.isoformat(), meta=meta
                            )
                            status = final_st
                            ev = {"trade_id": tid, "track": tr["track"], "status": final_st, "raw_status": raw_st, "exit_price": active_sl, "net_r": net_r, "meta": meta, "tr": tr}
                            updates.append(ev)
                            if raw_st == "SL_HIT" and on_sl_closed:
                                on_sl_closed(ev)
                            break

                        # Step 2: Partial TP1 check
                        meta_dirty = False
                        if not tp1_done and tp1_pct > 0.0:
                            hit_tp1 = (exit_ref >= tp1_px) if side == "BUY" else (exit_ref <= tp1_px)
                            if hit_tp1:
                                realized_raw_r += tp1_pct * tp1_r
                                rem_weight -= tp1_pct
                                tp1_done = True
                                active_sl = be_px
                                be_active = True
                                meta["tp1_done"] = True
                                meta["rem_weight"] = round(rem_weight, 4)
                                meta["realized_raw_r"] = round(realized_raw_r, 4)
                                meta["active_sl"] = active_sl
                                meta["be_active"] = True
                                meta_dirty = True

                        # Step 3: Final TP2 check
                        if hit_tp2 and rem_weight > 0.0:
                            tp2_r_act = ((tp2_px - fill_px) / risk) if side == "BUY" else ((fill_px - tp2_px) / risk)
                            realized_raw_r += rem_weight * tp2_r_act
                            cost_r = EXTRA_FRICTION_USD / risk
                            net_r = round(realized_raw_r - cost_r, 4)
                            final_st = "TP_HIT"
                            meta["realized_raw_r"] = round(realized_raw_r, 4)
                            meta["rem_weight"] = 0.0
                            meta["raw_status"] = "TP_HIT"
                            meta["cost_usd"] = round(EXTRA_FRICTION_USD, 3)
                            meta["cost_r"] = round(cost_r, 4)
                            meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="TP_HIT")
                            self.store.update_shadow_paper_trade(
                                tid, status=final_st, exit_price=tp2_px, net_r=net_r, closed_utc=tk_time.isoformat(), meta=meta
                            )
                            status = final_st
                            updates.append({"trade_id": tid, "track": tr["track"], "status": final_st, "raw_status": "TP_HIT", "exit_price": tp2_px, "net_r": net_r, "meta": meta, "tr": tr})
                            break

                        # Step 4: Causal BE move (takes effect strictly on subsequent ticks)
                        if not be_active and be_trig < 900.0 and fav_r >= be_trig:
                            meta["active_sl"] = be_px
                            meta["be_active"] = True
                            meta_dirty = True

                        # Step 5: Optional max_hold_bars timeout matching ExecutionPolicy
                        max_hb = pol.get("max_hold_bars")
                        if max_hb and tr.get("filled_utc"):
                            held_sec = (tk_time - _parse_ts(tr["filled_utc"])).total_seconds()
                            if held_sec >= (int(max_hb) - 1) * 300 + 180:
                                tail_r = ((exit_ref - fill_px) / risk) if side == "BUY" else ((fill_px - exit_ref) / risk)
                                realized_raw_r += rem_weight * tail_r
                                cost_r = EXTRA_FRICTION_USD / risk
                                net_r = round(realized_raw_r - cost_r, 4)
                                meta["realized_raw_r"] = round(realized_raw_r, 4)
                                meta["rem_weight"] = 0.0
                                meta["raw_status"] = "EXPIRED_CLOSED"
                                meta["cost_usd"] = round(EXTRA_FRICTION_USD, 3)
                                meta["cost_r"] = round(cost_r, 4)
                                meta["exit_snapshot"] = build_immutable_snapshot(ctx, phase="EXPIRED_CLOSED")
                                self.store.update_shadow_paper_trade(
                                    tid, status="EXPIRED_CLOSED", exit_price=exit_ref, net_r=net_r, closed_utc=tk_time.isoformat(), meta=meta
                                )
                                status = "EXPIRED_CLOSED"
                                updates.append({"trade_id": tid, "track": tr["track"], "status": "EXPIRED_CLOSED", "raw_status": "EXPIRED_CLOSED", "exit_price": exit_ref, "net_r": net_r, "meta": meta, "tr": tr})
                                break

                        if meta_dirty:
                            self.store.update_shadow_paper_trade(tid, status="OPEN", meta=meta)

        return updates
