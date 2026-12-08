"""Accumulated trades (trade_features_log.csv) par candidate rules dobara check karta hai.
Naya/badla rule sirf tab propose hota hai jab har half mein >=30 trades hon aur PF farq dono halves mein ho.
Proposals hamesha enabled=false, proposed=true (khud ON nahi hote). Usage: python update_lessons.py"""
import csv, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
MIN_N = 30
CANDIDATES = [
    ("counter_trend_d1", [{"feature": "with_d1", "op": "==", "value": False}]),
    ("counter_trend_h4", [{"feature": "with_h4", "op": "==", "value": False}]),
    ("late_ny_rollover", [{"feature": "pkt_hour", "op": "in", "value": [22, 23, 0, 1, 2]}]),
    ("asian_session", [{"feature": "pkt_hour", "op": "in", "value": [3, 4, 5, 6, 7, 8, 9, 10]}]),
    ("major_sweep_reversal", [{"feature": "sweep", "op": "==", "value": "major"}]),
    ("sell_side", [{"feature": "side", "op": "==", "value": "SELL"}]),
    ("buy_side", [{"feature": "side", "op": "==", "value": "BUY"}]),
]


def _conv(v):
    if v in ("True", "False"):
        return v == "True"
    try:
        return int(v)
    except Exception:
        try:
            return float(v)
        except Exception:
            return v if v != "" else None


def _match(row, cond):
    import lessons_guard as g
    for c in cond:
        v = row.get(c["feature"])
        if v is None or not g.OPS[c["op"]](v, c["value"]):
            return False
    return True


def _pf(rs):
    w = sum(x for x in rs if x > 0); l = -sum(x for x in rs if x < 0)
    return (w / l) if l else (99.0 if w else 0.0)


def propose(trade_log=None, lessons_path=None, write=True):
    tl = trade_log or os.path.join(HERE, "trade_features_log.csv")
    lp = lessons_path or os.path.join(HERE, "lessons.json")
    if not os.path.exists(tl):
        return []
    rows = [{k: _conv(v) for k, v in r.items()} for r in csv.DictReader(open(tl, newline="", encoding="utf-8"))]
    rows.sort(key=lambda r: str(r.get("ts_utc")))
    half = len(rows) // 2
    parts = (rows[:half], rows[half:])
    data = json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else {"rules": []}
    existing = {r["id"]: r for r in data["rules"]}
    props = []
    for rid, cond in CANDIDATES:
        ev, ok = {}, True
        for name, p in zip(("first_half", "second_half"), parts):
            hit = [float(r["R"]) for r in p if _match(r, cond)]
            rest = [float(r["R"]) for r in p if not _match(r, cond)]
            ev[name] = {"n_match": len(hit), "pf_match": round(_pf(hit), 2), "n_rest": len(rest), "pf_rest": round(_pf(rest), 2)}
            if len(hit) < MIN_N or not (_pf(hit) < _pf(rest)):
                ok = False
        if not ok:
            continue
        old = existing.get(rid)
        if old and old.get("enabled"):
            continue  # pehle se active
        prop = {"id": rid, "reason_urdu": f"Auto-proposal: {rid} wale trades ka PF baqi se kam (dono halves)", "condition": cond,
                "action": "warn", "enabled": False, "proposed": True, "evidence": {"source": "trade_features_log.csv", **ev}}
        props.append(prop)
        existing[rid] = prop
    if write and props:
        data["rules"] = list(existing.values())
        json.dump(data, open(lp, "w", encoding="utf-8"), indent=2)
    return props


if __name__ == "__main__":
    ps = propose()
    print(f"{len(ps)} proposal(s)" if ps else "Koi naya proposal nahi (sample < 30 ya farq dono halves mein nahi).")
    for p in ps:
        print(json.dumps(p, indent=1))
