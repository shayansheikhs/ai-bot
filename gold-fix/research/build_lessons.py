"""Forensics trades (research/forensics_trades.csv) se lessons.json evidence banata hai. Block sirf agar dono halves behtar."""
import json, os, pandas as pd
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
t = pd.read_csv(os.path.join(H, "research", "forensics_trades.csv"), parse_dates=["time"])
SPLIT = pd.Timestamp("2026-08-04", tz="UTC")
def st(x):
    w = x.R[x.R > 0].sum(); l = -x.R[x.R < 0].sum()
    return {"n": int(len(x)), "wr": round(100 * (x.R > 0).mean(), 1) if len(x) else None, "R": round(x.R.sum(), 1), "pf": round(w / l, 2) if l else None}
RULES = [
 ("counter_trend_d1", "Daily (D1) trend ke khilaf reversal trade - zyada tar SL", [{"feature": "with_d1", "op": "==", "value": False}], lambda d: ~d.with_d1),
 ("late_ny_rollover", "22:00-03:00 PKT (late NY / rollover) mein trade - kamzor nateeje", [{"feature": "pkt_hour", "op": "in", "value": [22, 23, 0, 1, 2]}], lambda d: d.pkt_hour.isin([22, 23, 0, 1, 2])),
 ("big_displacement_late", "CHoCH candle 0.5x ATR se bari - entry der se, move pehle hi ho chuka", [{"feature": "disp_atr", "op": ">", "value": 0.5}], lambda d: d.disp_atr > 0.5),
 ("major_sweep_reversal", "Major level (PDH/PDL/Asian) sweep par reversal minor se bhi kharab nikla", [{"feature": "sweep", "op": "==", "value": "major"}], lambda d: d.sweep == "major"),
 ("late_fill", "Limit 2+ candles der se fill hua (Aug-Nov mein kharab, May-Aug mein nahi)", [{"feature": "fill_delay", "op": ">", "value": 2}], lambda d: d.fill_delay > 2),
]
out = []
for rid, why, cond, fn in RULES:
    m = fn(t); hit = t[m]; keep = t[~m]
    ev = {"source": "research/forensics_trades.csv (Dukascopy May-Nov 2026, HF engine, RR 1:2, $0.30 cost)"}
    improved = []
    for name, part in (("A_May_Aug", t.time < SPLIT), ("B_Aug_Nov", t.time >= SPLIT)):
        ev[name] = {"matching_trades": st(hit[part[m]]), "all": st(t[part]), "after_rule": st(keep[part[~m]])}
        a = st(keep[part[~m]]); b = st(t[part]); improved.append((a["pf"] or 0) > (b["pf"] or 0) and a["R"] / max(1, a["n"]) > b["R"] / max(1, b["n"]))
    ev["improves_both_halves"] = bool(all(improved))
    act = "block" if all(improved) else "warn"
    if rid == "major_sweep_reversal" and act == "block":
        act = "warn"; ev["override"] = "Desk REQUIRE_MAJOR_LIQUIDITY=True hai - block se desk ka har signal ruk jata. Is liye sirf warn."
    out.append({"id": rid, "reason_urdu": why, "condition": cond, "action": act,
                "enabled": True, "proposed": False, "evidence": ev})
out.append({"id": "counter_trend_flip", "reason_urdu": "Sweep D1 aur H4 dono ke khilaf ho to reversal ki jagah trend ki taraf (continuation) socheyn",
            "condition": [{"feature": "with_d1", "op": "==", "value": False}, {"feature": "with_h4", "op": "==", "value": False}],
            "action": "flip", "enabled": False, "proposed": False,
            "evidence": {"source": "research/families_results.txt", "note": "Sweep-continuation RR 1:1.5: WR 43.6%/44.7%, PF 1.09/1.13, ~3.5/din. Edge chhota - default off (ENABLE_SWEEP_CONTINUATION)."}})
json.dump({"version": 1, "generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"), "rules": out},
          open(os.path.join(H, "lessons.json"), "w"), indent=2, default=str)
for r in out: print(r["id"], r["action"], r["evidence"].get("improves_both_halves"))
