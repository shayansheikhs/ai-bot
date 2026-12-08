"""Sweep-continuation paper report (research). Pehle download_dukascopy.sh se M5 CSV lein.
Usage: XAU_M5_CSV=data/<file>.csv python research/continuation_report.py --from 2026-11-01 --to 2026-11-05"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gold_config as cfg, hf_engine as H
ap = argparse.ArgumentParser(); ap.add_argument("--from", dest="f", required=True); ap.add_argument("--to", dest="t", required=True); a = ap.parse_args()
P = dict(swing_days=2, max_depth=1.5, mss_window=18, sl_buf=0.1, min_sl=1.0, expiry=12, rr=2.0, hold=288, one_at_a_time=False, gap=12)
t, m5 = H.run(a.f, a.t, P)
t = t[(~t.with_d1) & (~t.with_h4)]
rr = cfg.SWEEP_CONTINUATION_RR; o, h, l, c = [m5[k].values for k in ("open", "high", "low", "close")]
rows = []
for r in t.itertuples():
    side = -1 if r.side == "BUY" else 1; e = r.entry; risk = r.sl_usd; sl = e - side * risk; tp = e + side * rr * risk; res = "OPEN"
    for j in range(r.i_fill, min(r.i_fill + 288, len(c))):
        if (side == 1 and l[j] <= sl) or (side == -1 and h[j] >= sl): res = "SL"; break
        if j > r.i_fill and ((side == 1 and h[j] >= tp) or (side == -1 and l[j] <= tp)): res = "TP"; break
    R = (rr if res == "TP" else -1.0 if res == "SL" else 0.0) - 0.30 / risk
    rows.append((r.time.tz_convert("Asia/Karachi").strftime("%Y-%m-%d %H:%M PKT"), "BUY" if side == 1 else "SELL", round(e, 2), round(sl, 2), round(tp, 2), res, round(R, 2)))
for x in rows: print(*x)
done = [x for x in rows if x[5] != "OPEN"]
if done:
    print(f"Trades {len(done)} | WR {100*sum(x[5]=='TP' for x in done)/len(done):.0f}% | R {sum(x[6] for x in done):+.2f}")
