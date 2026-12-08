import csv, glob, statistics as st
from datetime import datetime
rows=[]
for f in sorted(glob.glob("/workspace/study/c*.csv")): rows+=list(csv.DictReader(open(f)))
for r in rows:
    for k in list(r):
        try: r[k]=float(r[k])
        except: pass
    d=datetime.strptime(r["ts_utc"],"%Y-%m-%d %H:%M"); r["hour"]=d.hour; r["dow"]=d.strftime("%a"); r["half"]="H1" if r["ts_utc"]<"2026-01-20" else "H2"
    r["with_d1"]= (r["d1_bias"]=="BULL")==(r["side"]=="BUY") if r["d1_bias"] in("BULL","BEAR") else "none"
    r["with_4h"]= "with" if (r["trend_4h"]=="BULL" and r["side"]=="BUY") or (r["trend_4h"]=="BEAR" and r["side"]=="SELL") else ("counter" if r["trend_4h"]!="NEUTRAL" else "neutral")
    rp=r["range_pos"]; r["zone"]= "ok" if (r["side"]=="BUY" and rp<=50) or (r["side"]=="SELL" and rp>=50) else "wrong"
    r["major"]=bool(r["major_tag"]) and r["major_tag"]!=""
def stats(L,key="R"):
    v=[x[key] for x in L if isinstance(x.get(key),float)]
    if not v: return "n=0"
    w=sum(1 for x in v if x>0); gp=sum(x for x in v if x>0); gl=-sum(x for x in v if x<0)
    return f"n={len(v):3d} win={100*w/len(v):5.1f}% avgR={st.mean(v):+.3f} totR={sum(v):+6.2f} PF={(gp/gl if gl else 99):.2f}"
def bucket(name,fn,key="R"):
    print(f"--- {name} ({key})"); g={}
    for r in rows: g.setdefault(fn(r),[]).append(r)
    for k in sorted(g,key=str): print(f"  {str(k):12s} {stats(g[k],key)}")
print("ALL", stats(rows)); 
for k in ("R","R_nobe","R_be15","R_partial","R_tp1only","R_fixed2R","R_fixed1R","R_timestop4h"): print(f"  exit {k:14s}", stats(rows,k))
bucket("side",lambda r:r["side"])
bucket("half",lambda r:r["half"])
bucket("4H trend vs side",lambda r:r["with_4h"])
bucket("D1 bias agrees",lambda r:r["with_d1"])
bucket("zone premium/discount",lambda r:r["zone"])
bucket("major level (strict)",lambda r:r["major"])
bucket("RVOL",lambda r:"<0.95" if r["rvol"]<0.95 else ("<1.2" if r["rvol"]<1.2 else ">=1.2"))
bucket("session",lambda r:r["session"])
bucket("killzone",lambda r:r.get("in_killzone"))
bucket("hour UTC",lambda r:int(r["hour"])//3*3)
bucket("dow",lambda r:r["dow"])
bucket("SL/ATR",lambda r:"<=0.75" if r["sl_in_atr"]<=0.75 else ("<=1.25" if r["sl_in_atr"]<=1.25 else ">1.25"))
bucket("TP1 R",lambda r:"<=2" if r.get("tp1_r",0)<=2 else ("<=3" if r["tp1_r"]<=3 else ">3"))
bucket("plan",lambda r:r["plan"])
bucket("order",lambda r:r.get("order_type"))
bucket("grade",lambda r:r["grade"])
bucket("BOS",lambda r:r.get("bos"))
bucket("fvg_fresh",lambda r:r.get("fvg_fresh"))
bucket("MFE>=1R",lambda r:r["mfe_r"]>=1)
print("\n==== robustness per half")
F={"all":lambda r:True,"rvol>=1.2":lambda r:r["rvol"]>=1.2,"killzone":lambda r:r.get("in_killzone")==1.0 or r.get("in_killzone")=="True",
"NY+ASIAN":lambda r:r["session"] in("NEW YORK","ASIAN"),"not OFF/LON":lambda r:r["session"] not in("OFF-SESSION","LONDON"),
"zone ok":lambda r:r["zone"]=="ok","zone wrong":lambda r:r["zone"]=="wrong","major":lambda r:r["major"],"no counter4h":lambda r:r["with_4h"]!="counter",
"rvol1.2+notOFF/LON":lambda r:r["rvol"]>=1.2 and r["session"] not in("OFF-SESSION","LONDON"),
"rvol1.2+notOFF/LON+no counter":lambda r:r["rvol"]>=1.2 and r["session"] not in("OFF-SESSION","LONDON") and r["with_4h"]!="counter",
"current-like (zone ok+major+rvol.95)":lambda r:r["zone"]=="ok" and r["major"] and r["rvol"]>=0.95}
for n,f in F.items():
    for key in ("R","R_nobe"):
        print(f"{n:38s} {key:7s} H1: {stats([r for r in rows if f(r) and r['half']=='H1'],key)} | H2: {stats([r for r in rows if f(r) and r['half']=='H2'],key)}")
