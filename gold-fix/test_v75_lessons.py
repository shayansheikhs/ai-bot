import json, os, csv
import gold_config as cfg, lessons_guard as g, lesson_learning as ll, update_lessons as ul

RULES = [{"id": "ct", "condition": [{"feature": "with_d1", "op": "==", "value": False}], "action": "block", "enabled": True},
         {"id": "late", "condition": [{"feature": "pkt_hour", "op": "in", "value": [22, 23]}], "action": "warn", "enabled": True},
         {"id": "prop", "condition": [{"feature": "side", "op": "==", "value": "BUY"}], "action": "block", "enabled": False, "proposed": True}]

def test_evaluate_block_warn_and_skip_missing():
    r = g.evaluate({"with_d1": False, "pkt_hour": 23, "side": "BUY"}, RULES)
    assert len(r["block"]) == 1 and len(r["warn"]) == 1
    assert g.evaluate({"pkt_hour": 10}, RULES) == {"block": [], "warn": [], "flip": []}

def test_lessons_json_valid():
    rules = g.load_lessons()
    assert rules and all("evidence" in r and "action" in r for r in rules)
    assert all(not r.get("enabled") for r in rules if r.get("proposed"))

def test_record_and_propose(tmp_path):
    fp, tl, lp_, lj = tmp_path / "f.csv", tmp_path / "t.csv", tmp_path / "l.csv", tmp_path / "lessons.json"
    json.dump({"rules": []}, open(lj, "w"))
    for i in range(160):
        key = f"k{i}"; d1 = i % 2 == 0
        ll.save_signal_features(key, "BUY", {"features": {"with_d1": d1, "with_h4": True, "pkt_hour": 12, "sweep": "minor"}}, path=fp)
        st = "LOSS_SL" if (not d1 or i % 6 == 0) else "WIN_TP2"
        assert ll.record_outcome({"key": key, "ts_utc": f"2026-01-01 00:{i // 60:02d}:{i % 60:02d}"}, st, feat_path=fp, trade_log=tl, loss_log=lp_)
    assert sum(1 for _ in open(lp_)) > 1
    props = ul.propose(trade_log=tl, lessons_path=lj)
    ids = [p["id"] for p in props]
    assert "counter_trend_d1" in ids and all(p["enabled"] is False and p["proposed"] for p in props)
