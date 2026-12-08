"""
comex_adapter.py - Optional CME COMEX GC Futures Order Flow Adapter & Quantitative Analyzer.

Supports licensed trade-level (aggressor-side) and Level-2 order book depth feeds
(e.g., Rithmic, dxFeed, CQG). Validates sequence numbers, timestamps, trade IDs,
price levels, and finite volumes; detects data gaps & resets/marks CVD discontinuities.
When no licensed COMEX feed is configured/available, strictly reports UNAVAILABLE
for every metric and NEVER fabricates L2 depth, Delta, CVD, Stacked Imbalances,
Absorption, Pulling/Stacking, or Iceberg orders.
"""
import math
import os
from collections import defaultdict
from datetime import datetime, timezone


REQUIRED_COMEX_FEEDS = [
    "CME COMEX GC Futures Level-2 Depth (MBO / MBP)",
    "CME COMEX GC Futures Executed Trade Tape with Aggressor Side",
]


class ComexOrderFlowAdapter:
    """Base adapter interface for optional COMEX GC Futures order flow data."""

    provider_name = "BASE_ADAPTER"

    def is_available(self):
        return False

    def fetch_snapshot(self):
        """Return {"depth_snapshots": [...], "trades": [...], "gc_price": float} or None."""
        return None


class UnavailableComexAdapter(ComexOrderFlowAdapter):
    """Strict honest fallback when no licensed COMEX GC feed is configured."""

    provider_name = "UNCONFIGURED"

    def is_available(self):
        return False

    def fetch_snapshot(self):
        return None


class ComexOrderFlowAnalyzer:
    """
    Processes authentic COMEX GC L2 depth snapshots and aggressor-side trade tape prints.
    Snapshot format:
      depth_snapshots: [{"ts": epoch_s, "bids": [(price, qty), ...], "asks": [(price, qty), ...]}]
      trades: [{"ts": epoch_s, "price": float, "size": float, "aggressor": "BUY"|"SELL"}]
    """

    def __init__(self, tick_size=0.10, large_trade_threshold=25.0):
        self.tick_size = float(tick_size)
        self.large_trade_threshold = float(large_trade_threshold)

    @staticmethod
    def _snap_price_key(px):
        return round(float(px), 2)

    def analyze(self, depth_snapshots, trades, spot_price=None, provider_name="LICENSED_COMEX", gap_threshold_sec=120):
        depth_snapshots = depth_snapshots or []
        trades = trades or []
        if not depth_snapshots and not trades:
            return unavailable_payload(spot_price=spot_price, reason="Empty COMEX snapshot/tape")

        # 1. Validate sequence numbers, timestamps, trade IDs, finite prices/volumes & detect CVD discontinuities
        bid_vol = 0.0
        ask_vol = 0.0
        footprint = defaultdict(lambda: {"bid_vol": 0.0, "ask_vol": 0.0, "total_vol": 0.0, "delta": 0.0, "prints": 0})
        bar_deltas = []
        cvd = 0.0
        cur_bucket_ts = None
        cur_bucket_delta = 0.0
        cur_bucket_last_px = None
        large_trades = []
        cvd_discontinuities = []
        seen_trade_ids = set()
        prev_seq = None
        prev_ts = None
        rejected_trades = 0

        for tr in trades:
            tid = tr.get("trade_id")
            if tid is not None:
                if tid in seen_trade_ids:
                    rejected_trades += 1
                    continue
                seen_trade_ids.add(tid)
            try:
                raw_px = float(tr["price"])
                sz = float(tr["size"])
                ts = int(tr.get("ts") or 0)
            except Exception:
                rejected_trades += 1
                continue
            if not (math.isfinite(raw_px) and math.isfinite(sz)) or raw_px <= 0 or sz <= 0 or ts <= 0:
                rejected_trades += 1
                continue
            if prev_ts is not None and ts < prev_ts:
                rejected_trades += 1
                continue

            seq = tr.get("seq")
            if seq is not None and prev_seq is not None and int(seq) > int(prev_seq) + 1:
                cvd_discontinuities.append({
                    "type": "SEQUENCE_GAP",
                    "from_seq": prev_seq,
                    "to_seq": int(seq),
                    "ts": ts,
                    "cvd_before_reset": round(cvd + cur_bucket_delta, 2),
                })
                cvd = 0.0
                cur_bucket_delta = 0.0
            elif prev_ts is not None and (ts - prev_ts) > int(gap_threshold_sec):
                cvd_discontinuities.append({
                    "type": "TIME_GAP",
                    "gap_sec": ts - prev_ts,
                    "ts": ts,
                    "cvd_before_reset": round(cvd + cur_bucket_delta, 2),
                })
                cvd = 0.0
                cur_bucket_delta = 0.0

            if seq is not None:
                prev_seq = int(seq)
            prev_ts = ts

            px = self._snap_price_key(raw_px)
            agg = str(tr.get("aggressor", "")).upper()
            b_ts = (ts // 60) * 60

            if agg == "BUY":
                ask_vol += sz
                footprint[px]["ask_vol"] += sz
                footprint[px]["delta"] += sz
                d = sz
            elif agg == "SELL":
                bid_vol += sz
                footprint[px]["bid_vol"] += sz
                footprint[px]["delta"] -= sz
                d = -sz
            else:
                continue

            footprint[px]["total_vol"] += sz
            footprint[px]["prints"] += 1

            if sz >= self.large_trade_threshold:
                large_trades.append({"ts": ts, "price": px, "size": sz, "aggressor": agg})

            if cur_bucket_ts is None:
                cur_bucket_ts = b_ts
            if b_ts != cur_bucket_ts:
                cvd += cur_bucket_delta
                bar_deltas.append({"ts": cur_bucket_ts, "delta": round(cur_bucket_delta, 2), "cvd": round(cvd, 2), "close": cur_bucket_last_px})
                cur_bucket_ts = b_ts
                cur_bucket_delta = 0.0
            cur_bucket_delta += d
            cur_bucket_last_px = px

        if cur_bucket_ts is not None:
            cvd += cur_bucket_delta
            bar_deltas.append({"ts": cur_bucket_ts, "delta": round(cur_bucket_delta, 2), "cvd": round(cvd, 2), "close": cur_bucket_last_px})

        total_delta = round(ask_vol - bid_vol, 2)

        # 2. Delta Divergence across minute buckets
        delta_divergence = []
        if len(bar_deltas) >= 2:
            prev, curr = bar_deltas[-2], bar_deltas[-1]
            if prev["close"] is not None and curr["close"] is not None:
                if curr["close"] > prev["close"] and curr["delta"] < 0 and curr["delta"] < prev["delta"]:
                    delta_divergence.append({"type": "BEARISH_DELTA_DIVERGENCE", "price": curr["close"], "delta": curr["delta"], "cvd": curr["cvd"]})
                elif curr["close"] < prev["close"] and curr["delta"] > 0 and curr["delta"] > prev["delta"]:
                    delta_divergence.append({"type": "BULLISH_DELTA_DIVERGENCE", "price": curr["close"], "delta": curr["delta"], "cvd": curr["cvd"]})

        # 3. Footprint Table + Stacked Imbalances (>= 3 consecutive 3:1 diagonal/level imbalances)
        sorted_levels = sorted(footprint.keys())
        footprint_rows = []
        buy_imb_levels = []
        sell_imb_levels = []
        for idx, px in enumerate(sorted_levels):
            cell = footprint[px]
            b_v = cell["bid_vol"]
            a_v = cell["ask_vol"]
            below_bv = footprint[sorted_levels[idx - 1]]["bid_vol"] if idx > 0 else b_v
            above_av = footprint[sorted_levels[idx + 1]]["ask_vol"] if idx + 1 < len(sorted_levels) else a_v
            is_buy_imb = a_v >= 3.0 * max(below_bv, 1.0) and a_v >= 5.0
            is_sell_imb = b_v >= 3.0 * max(above_av, 1.0) and b_v >= 5.0
            if is_buy_imb:
                buy_imb_levels.append(px)
            if is_sell_imb:
                sell_imb_levels.append(px)
            footprint_rows.append({
                "price": px,
                "bid_vol": round(b_v, 2),
                "ask_vol": round(a_v, 2),
                "total_vol": round(cell["total_vol"], 2),
                "delta": round(cell["delta"], 2),
                "buy_imbalance": is_buy_imb,
                "sell_imbalance": is_sell_imb,
            })

        def _find_stacks(levels):
            if len(levels) < 3:
                return []
            stacks = []
            run = [levels[0]]
            for lv in levels[1:]:
                if abs((lv - run[-1]) - self.tick_size) <= self.tick_size * 0.55 or (lv - run[-1]) <= self.tick_size * 1.5:
                    run.append(lv)
                else:
                    if len(run) >= 3:
                        stacks.append({"start": run[0], "end": run[-1], "count": len(run)})
                    run = [lv]
            if len(run) >= 3:
                stacks.append({"start": run[0], "end": run[-1], "count": len(run)})
            return stacks

        stacked_imbalances = {
            "buy_stacks": _find_stacks(buy_imb_levels),
            "sell_stacks": _find_stacks(sell_imb_levels),
        }

        # 4. Real Order Book Heatmap + Max Displayed Resting Liquidity + Pulling/Stacking + Icebergs
        order_book_heatmap = defaultdict(lambda: {"bid_depth": 0.0, "ask_depth": 0.0, "snapshots": 0})
        max_displayed = defaultdict(float)
        for snap in depth_snapshots:
            for px, qty in snap.get("bids") or []:
                k = self._snap_price_key(px)
                q = float(qty)
                order_book_heatmap[k]["bid_depth"] += q
                order_book_heatmap[k]["snapshots"] += 1
                max_displayed[k] = max(max_displayed[k], q)
            for px, qty in snap.get("asks") or []:
                k = self._snap_price_key(px)
                q = float(qty)
                order_book_heatmap[k]["ask_depth"] += q
                order_book_heatmap[k]["snapshots"] += 1
                max_displayed[k] = max(max_displayed[k], q)

        heatmap_levels = [
            {
                "price": k,
                "avg_bid_depth": round(v["bid_depth"] / max(v["snapshots"], 1), 2),
                "avg_ask_depth": round(v["ask_depth"] / max(v["snapshots"], 1), 2),
            }
            for k, v in sorted(order_book_heatmap.items())
        ]

        # Liquidity Pulling & Stacking between last two snapshots
        pulling_stacking = []
        if len(depth_snapshots) >= 2:
            prev_s, curr_s = depth_snapshots[-2], depth_snapshots[-1]
            for side_key, side_label in (("bids", "BID"), ("asks", "ASK")):
                p_map = {self._snap_price_key(px): float(q) for px, q in (prev_s.get(side_key) or [])}
                c_map = {self._snap_price_key(px): float(q) for px, q in (curr_s.get(side_key) or [])}
                for k in sorted(set(p_map) | set(c_map)):
                    diff = round(c_map.get(k, 0.0) - p_map.get(k, 0.0), 2)
                    if abs(diff) >= 10.0:
                        pulling_stacking.append({
                            "price": k,
                            "side": side_label,
                            "action": "STACKED" if diff > 0 else "PULLED",
                            "delta_qty": diff,
                        })

        # Possible Iceberg Orders & Order-Book Absorption
        icebergs = []
        absorption_events = []
        for row in footprint_rows:
            px = row["price"]
            disp = max_displayed.get(px, 0.0)
            if disp > 0 and row["total_vol"] >= max(disp * 1.5, 30.0):
                icebergs.append({
                    "price": px,
                    "executed_vol": row["total_vol"],
                    "max_displayed_depth": round(disp, 2),
                    "ratio": round(row["total_vol"] / disp, 2),
                    "note": "Executed volume exceeded visible resting depth (possible iceberg)",
                })
            if row["total_vol"] >= 40.0 and abs(row["delta"]) >= 20.0:
                absorption_events.append({
                    "price": px,
                    "total_vol": row["total_vol"],
                    "delta": row["delta"],
                    "side": "PASSIVE_BUY_ABSORPTION" if row["delta"] < 0 else "PASSIVE_SELL_ABSORPTION",
                })

        # 5. Futures-to-Spot Price Basis Monitoring
        gc_mid = None
        if depth_snapshots:
            last_s = depth_snapshots[-1]
            best_bid = max((float(p) for p, _ in (last_s.get("bids") or [])), default=None)
            best_ask = min((float(p) for p, _ in (last_s.get("asks") or [])), default=None)
            if best_bid is not None and best_ask is not None:
                gc_mid = round((best_bid + best_ask) / 2.0, 2)
        if gc_mid is None and trades:
            gc_mid = round(float(trades[-1]["price"]), 2)

        basis_usd = round(gc_mid - float(spot_price), 2) if (gc_mid is not None and spot_price is not None) else None
        basis_bps = round(10000.0 * basis_usd / float(spot_price), 2) if (basis_usd is not None and float(spot_price) > 0) else None

        return {
            "ok": True,
            "available": True,
            "status": "ACTIVE",
            "feed_provider": provider_name,
            "classification": "REAL_COMEX_ORDERFLOW",
            "order_book_heatmap": heatmap_levels,
            "bid_executed_volume": round(bid_vol, 2),
            "ask_executed_volume": round(ask_vol, 2),
            "total_executed_volume": round(bid_vol + ask_vol, 2),
            "volume_delta": total_delta,
            "cvd": round(cvd, 2),
            "cvd_discontinuities": cvd_discontinuities,
            "rejected_trades": rejected_trades,
            "delta_divergence": delta_divergence,
            "footprint_chart": footprint_rows,
            "stacked_imbalances": stacked_imbalances,
            "absorption_events": absorption_events,
            "liquidity_pulling_stacking": pulling_stacking,
            "iceberg_candidates": icebergs,
            "large_trades": large_trades,
            "futures_to_spot_basis": {
                "gc_price": gc_mid,
                "spot_price": spot_price,
                "basis_usd": basis_usd,
                "basis_bps": basis_bps,
            },
            "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def unavailable_payload(spot_price=None, reason=None):
    """Explicit HONEST UNAVAILABLE payload — zero fabricated order flow metrics."""
    return {
        "ok": True,
        "available": False,
        "status": "UNAVAILABLE",
        "feed_provider": os.environ.get("COMEX_FEED_PROVIDER") or None,
        "classification": "UNAVAILABLE",
        "reason": reason or "Licensed CME COMEX GC Futures depth/tape feed is not configured.",
        "required_feeds": list(REQUIRED_COMEX_FEEDS),
        "order_book_heatmap": None,
        "bid_executed_volume": None,
        "ask_executed_volume": None,
        "total_executed_volume": None,
        "volume_delta": None,
        "cvd": None,
        "delta_divergence": None,
        "footprint_chart": None,
        "stacked_imbalances": None,
        "absorption_events": None,
        "liquidity_pulling_stacking": None,
        "iceberg_candidates": None,
        "large_trades": None,
        "futures_to_spot_basis": {
            "gc_price": None,
            "spot_price": spot_price,
            "basis_usd": None,
            "basis_bps": None,
        },
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def get_comex_orderflow_snapshot(spot_price=None, adapter=None):
    """Fetch and analyze COMEX order flow from configured licensed adapter, else return UNAVAILABLE."""
    adp = adapter or UnavailableComexAdapter()
    if not adp.is_available():
        return unavailable_payload(spot_price=spot_price)
    snap = adp.fetch_snapshot()
    if not snap:
        return unavailable_payload(spot_price=spot_price, reason=f"{adp.provider_name} returned no active snapshot")
    analyzer = ComexOrderFlowAnalyzer()
    return analyzer.analyze(
        depth_snapshots=snap.get("depth_snapshots"),
        trades=snap.get("trades"),
        spot_price=spot_price,
        provider_name=getattr(adp, "provider_name", "LICENSED_COMEX"),
    )
