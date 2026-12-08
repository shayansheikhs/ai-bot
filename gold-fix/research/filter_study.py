"""Filter study (v7 research): simplified liquidity-sweep reversal on GC=F with optional filters.
Simplified proxy of the desk logic -- NOT the full desk. Run: python research/filter_study.py
Data: yfinance GC=F + DX-Y.NYB (1h ~2y, 15m ~60d). Costs: $0.35 round-trip spread/slippage."""
import sys, itertools, pandas as pd, numpy as np
D = sys.argv[1] if len(sys.argv) > 1 else "/workspace"
COST = 0.35
FOMC = ["2024-06-12","2024-07-31","2024-09-18","2024-11-07","2024-12-18","2025-01-29","2025-03-19","2025-05-07",
        "2025-06-18","2025-07-30","2025-09-17","2025-10-29","2025-12-10","2026-01-28","2026-03-18","2026-04-29",
        "2026-06-17","2026-07-29","2026-09-16","2026-10-28"]

def load(t, i):
    d = pd.read_pickle(f"{D}/{t}_{i}.pkl")
    if isinstance(d.columns, pd.MultiIndex): d.columns = d.columns.get_level_values(0)
    d.index = pd.to_datetime(d.index, utc=True); return d[["Open","High","Low","Close"]].dropna()

def prep(tf, lookback):
    g = load("GC=F", tf); x = load("DX-Y.NYB", tf)["Close"].reindex(g.index, method="ffill")
    tr = pd.concat([g.High-g.Low, (g.High-g.Close.shift()).abs(), (g.Low-g.Close.shift()).abs()],axis=1).max(axis=1)
    g["atr"] = tr.rolling(14).mean(); g["atr_r"] = g.atr / g.atr.rolling(200).median()
    g["ph"] = g.High.shift(1).rolling(lookback).max(); g["pl"] = g.Low.shift(1).rolling(lookback).min()
    dly = g.Close.resample("1D").last().dropna(); de = dly.ewm(span=20).mean()
    g["d_up"] = (dly > de).shift(1).reindex(g.index, method="ffill")          # yesterday's close vs EMA20 (no lookahead)
    h4 = g.Close.resample("4h").last().dropna(); h4e = h4.ewm(span=50).mean()
    g["h4_up"] = (h4 > h4e).shift(1).reindex(g.index, method="ffill")
    bars = 4 if tf == "1h" else 8
    g["dxy_ret"] = x.pct_change(bars)
    return g

def blocked_news(ts):
    h = ts.hour + ts.minute/60
    if ts.weekday() == 4 and ts.day <= 7 and 12 <= h < 15: return True          # NFP (first Fri, 12:30/13:30 UTC)
    if 10 <= ts.day <= 15 and 12 <= h < 15 and ts.weekday() < 5: return True   # approx CPI window (mid-month 8:30 ET)
    if ts.strftime("%Y-%m-%d") in FOMC and 17.5 <= h < 21: return True
    return False

def run(g, f, maxhold, rr=2.0):
    o,hi,lo,c = g.Open.values,g.High.values,g.Low.values,g.Close.values; idx=g.index; out=[]; i=210; n=len(g)
    while i < n-1:
        side=None
        if hi[i] > g.ph.iat[i] and c[i] < g.ph.iat[i]: side=-1
        elif lo[i] < g.pl.iat[i] and c[i] > g.pl.iat[i]: side=1
        if side is None: i+=1; continue
        ts=idx[i+1]; h=ts.hour; a=g.atr.iat[i]; ok=True
        if f.get("killzone") and not (7<=h<10 or 12<=h<16): ok=False
        if f.get("no_rollover") and (20<=h<=23): ok=False
        if f.get("htf") and not ((g.d_up.iat[i]==(side==1)) and (g.h4_up.iat[i]==(side==1))): ok=False
        if f.get("atr") and not (0.8 <= g.atr_r.iat[i] <= 1.6): ok=False
        if f.get("dxy") and not (np.sign(g.dxy_ret.iat[i]) == -side): ok=False
        if f.get("news") and blocked_news(ts): ok=False
        if f.get("buy_only") and side==-1: ok=False
        if not ok: i+=1; continue
        e=o[i+1]; sl = hi[i]+0.1*a if side==-1 else lo[i]-0.1*a; risk=abs(e-sl)
        if risk < 0.3*a or (side==-1 and sl<=e) or (side==1 and sl>=e): i+=1; continue
        tp=e+side*rr*risk; r=None
        for j in range(i+1, min(i+1+maxhold, n)):
            if (side==1 and lo[j]<=sl) or (side==-1 and hi[j]>=sl): r=-1.0; break
            if (side==1 and hi[j]>=tp) or (side==-1 and lo[j]<=tp): r=rr; break
        else: r = side*(c[j]-e)/risk
        r -= COST/risk; out.append((ts, side, r)); i=j+1
    return pd.DataFrame(out, columns=["ts","side","r"])

def st(t):
    if len(t)==0: return dict(n=0,wr=0,R=0,pf=0,dd=0)
    r=t.r; eq=r.cumsum(); dd=(eq.cummax()-eq).max(); w=r[r>0].sum(); l=-r[r<0].sum()
    return dict(n=len(r), wr=round(100*(r>0).mean(),1), R=round(r.sum(),2), pf=round(w/l,2) if l else 99, dd=round(dd,2))

VARIANTS = {"baseline":{}, "killzone":{"killzone":1}, "no_rollover":{"no_rollover":1}, "htf_align":{"htf":1},
  "atr_regime":{"atr":1}, "dxy_confirm":{"dxy":1}, "news_blackout":{"news":1}, "buy_only":{"buy_only":1},
  "kz+htf":{"killzone":1,"htf":1}, "kz+news":{"killzone":1,"news":1}, "htf+dxy":{"htf":1,"dxy":1},
  "kz+htf+news":{"killzone":1,"htf":1,"news":1}, "kz+htf+atr+news":{"killzone":1,"htf":1,"atr":1,"news":1},
  "all":{"killzone":1,"htf":1,"atr":1,"dxy":1,"news":1,"no_rollover":1}}

if __name__ == "__main__":
    for tf, lb, mh in [("1h", 24, 24), ("15m", 96, 64)]:
        g = prep(tf, lb); mid = g.index[210 + (len(g)-210)//2]
        print(f"\n=== {tf}  {g.index[0].date()} -> {g.index[-1].date()}  split {mid.date()} ===")
        print(f"{'variant':18s} | {'ALL n  wr%   R    PF   DD':28s} | {'IS(1st half) n wr R PF':24s} | OOS(2nd half) n wr R PF")
        for k,f in VARIANTS.items():
            t=run(g,f,mh); a=st(t); s1=st(t[t.ts<mid]); s2=st(t[t.ts>=mid])
            print(f"{k:18s} | {a['n']:4d} {a['wr']:5.1f} {a['R']:6.2f} {a['pf']:5.2f} {a['dd']:5.2f} | {s1['n']:3d} {s1['wr']:5.1f} {s1['R']:6.2f} {s1['pf']:5.2f} | {s2['n']:3d} {s2['wr']:5.1f} {s2['R']:6.2f} {s2['pf']:5.2f}")
