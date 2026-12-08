"""Lessons guard: lessons.json ke rules signal par lagata hai (block / warn / flip). Features na milen to rule skip."""
import json, os
from datetime import datetime, timezone
import gold_config as cfg

HERE = os.path.dirname(os.path.abspath(__file__))
LESSONS_FILE = os.path.join(HERE, "lessons.json")
OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
       "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, "in": lambda a, b: a in b}


def load_lessons(path=None):
    try:
        with open(path or LESSONS_FILE, encoding="utf-8") as f:
            return json.load(f).get("rules", [])
    except Exception:
        return []


def _ema(v, span):
    k = 2 / (span + 1); e = v[0]
    for x in v[1:]:
        e = x * k + e * (1 - k)
    return e


def desk_features(source, side, rep3=None, now=None):
    """Signal ke features jo desk se nikal sakte hain. Jo na nikle wo None."""
    now = now or datetime.now(timezone.utc)
    f = {"side": side, "pkt_hour": (now.hour + 5) % 24, "reversal": True}
    try:
        d1 = source.get_rates("D1", 120); h4 = source.get_rates("H4", 200)
        f["d1_up"] = d1["close"][-1] > _ema(d1["close"], 20) if d1 else None
        f["h4_up"] = h4["close"][-1] > _ema(h4["close"], 50) if h4 else None
    except Exception:
        f["d1_up"] = f["h4_up"] = None
    up = side == "BUY"
    f["with_d1"] = None if f["d1_up"] is None else (f["d1_up"] == up)
    f["with_h4"] = None if f["h4_up"] is None else (f["h4_up"] == up)
    rep3 = rep3 or {}
    f["sweep"] = ("major" if rep3.get("major_liquidity") else "minor") if rep3 else None
    f["disp_atr"] = rep3.get("disp_atr")          # desk abhi ye nahi deta -> None (rule skip)
    f["fill_delay"] = rep3.get("fill_delay")
    return f


def evaluate(features, rules=None):
    """Returns {"block": [...], "warn": [...], "flip": [...]} sirf enabled rules ke liye."""
    out = {"block": [], "warn": [], "flip": []}
    for r in rules if rules is not None else load_lessons():
        if not r.get("enabled") or r.get("proposed"):
            continue
        ok = True
        for c in r.get("condition", []):
            v = features.get(c["feature"])
            if v is None:
                ok = False; break
            if not OPS[c["op"]](v, c["value"]):
                ok = False; break
        if ok:
            act = r.get("action", "warn")
            out.get(act, out["warn"]).append(f"LESSON {r['id']}: {r.get('reason_urdu', r['id'])}")
    return out


def guard(source, side, rep3=None, now=None):
    if not getattr(cfg, "USE_LESSONS_GUARD", True):
        return {"block": [], "warn": [], "flip": [], "features": {}}
    f = desk_features(source, side, rep3, now)
    res = evaluate(f)
    if not getattr(cfg, "LESSONS_GUARD_ALLOW_BLOCK", False):
        res["warn"] = res["block"] + res["warn"]; res["block"] = []
    res["features"] = f
    return res
