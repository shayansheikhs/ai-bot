"""High-frequency SMC research engine (loosened desk logic) + per-trade features. Paper only."""
import json, numpy as np, pandas as pd
import os
CSV=os.environ.get("XAU_M5_CSV","/workspace/xau_m5.csv"); SPREAD=0.30
CAL=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"hist_calendar.json")))["events"]
NEWS=np.array(sorted(x.timestamp() for x in pd.to_datetime([e["time_utc"] for e in CAL],utc=True)))

def load(start, end):
    d=pd.read_csv(CSV); d["t"]=pd.to_datetime(d.timestamp,unit="ms",utc=True); d=d.set_index("t")[["open","high","low","close"]]
    return d[(d.index>=pd.Timestamp(start,tz="UTC")-pd.Timedelta(days=200))&(d.index<pd.Timestamp(end,tz="UTC"))]

def rs(d,rule):
    return d.resample(rule,label="left",closed="left").agg({"open":"first","high":"max","low":"min","close":"last"}).dropna()

def closed_map(src, htf, rule, col):
    """value of htf[col] from last CLOSED htf bar at each src time."""
    s=htf[col].copy(); s.index=s.index+pd.Timedelta(rule)   # available at bar end
    return s.reindex(src.index, method="ffill")

def atr(x,n=14):
    tr=pd.concat([x.high-x.low,(x.high-x.close.shift()).abs(),(x.low-x.close.shift()).abs()],axis=1).max(axis=1)
    return tr.rolling(n).mean()

def build(start,end):
    m5=load(start,end); m15=rs(m5,"15min"); h1=rs(m5,"1h"); h4=rs(m5,"4h"); d1=rs(m5,"1D")
    h1["atr"]=atr(h1); h1["atr_r"]=h1.atr/h1.atr.rolling(200).median(); h1["ema50"]=h1.close.ewm(span=50).mean()
    h1["rh"]=h1.high.rolling(48).max(); h1["rl"]=h1.low.rolling(48).min()
    h4["ema50"]=h4.close.ewm(span=50).mean(); d1["ema20"]=d1.close.ewm(span=20).mean()
    f=pd.DataFrame(index=m5.index)
    for c in ["atr","atr_r","ema50","rh","rl","close"]: f["h1_"+c]=closed_map(m5,h1,"1h",c)
    f["h4_up"]=closed_map(m5,h4.assign(u=(h4.close>h4.ema50).astype(float)),"4h","u")
    f["d1_up"]=closed_map(m5,d1.assign(u=(d1.close>d1.ema20).astype(float)),"1D","u")
    f["pdh"]=closed_map(m5,d1,"1D","high"); f["pdl"]=closed_map(m5,d1,"1D","low")
    # Asian range (00-07 UTC) of current day, available after 07:00
    a=m5[(m5.index.hour<7)]; ah=a.high.groupby(a.index.date).max(); al=a.low.groupby(a.index.date).min()
    dd=pd.Series(m5.index.date,index=m5.index); after=m5.index.hour>=7
    f["ash"]=np.where(after,dd.map(ah),np.nan); f["asl"]=np.where(after,dd.map(al),np.nan)
    # M15 fractal swings (2L/2R), confirmed 2 bars later
    hh=m15.high; ll=m15.low
    fh=(hh>hh.shift(1))&(hh>hh.shift(2))&(hh>hh.shift(-1))&(hh>hh.shift(-2))
    fl=(ll<ll.shift(1))&(ll<ll.shift(2))&(ll<ll.shift(-1))&(ll<ll.shift(-2))
    sw=[]  # (avail_time, price, type)
    for t in m15.index[fh]: sw.append((t+pd.Timedelta("45min"), hh[t], 1))
    for t in m15.index[fl]: sw.append((t+pd.Timedelta("45min"), ll[t], -1))
    return m5,f,sorted(sw)

M1T=M1H=M1L=M1C=None
def load_m1():
    global M1T,M1H,M1L,M1C
    import glob
    d=pd.read_csv(glob.glob(os.environ.get("XAU_M1_GLOB","/workspace/duka/m1/*.csv"))[0]); M1T=d.timestamp.values/1000.0
    M1H,M1L,M1C=d.high.values,d.low.values,d.close.values

def run(start,end,P):
    if P.get("entry") in ("m1_choch","deep_m1") and M1T is None: load_m1()
    m5,f,sw=build(start,end); T=m5.index; o,h,l,c=[m5[k].values for k in ["open","high","low","close"]]
    ts=np.array([x.timestamp() for x in T],dtype=float); n=len(T); F={k:f[k].values for k in f}
    i0=int(np.searchsorted(ts,pd.Timestamp(start,tz="UTC").timestamp()))
    sw_t=np.array([s[0].timestamp() for s in sw]); sw_p=np.array([s[1] for s in sw]); sw_k=np.array([s[2] for s in sw])
    trades=[]; i=i0; busy=0
    while i<n-300:
        A=F["h1_atr"][i]
        if not A==A: i+=1; continue
        # liquidity pool: recent unbroken-ish M15 swings (last 24h) + majors
        m=(sw_t<=ts[i])&(sw_t>ts[i]-86400*P["swing_days"])
        levels=[]
        for p,k in zip(sw_p[m],sw_k[m]): levels.append((p,k,"minor_swing"))
        for nm,k in (("pdh",1),("pdl",-1),("ash",1),("asl",-1)):
            v=F[nm][i]
            if v==v: levels.append((v,k,nm.upper()))
        ev=None
        for p,k,nm in levels:
            if k==1 and h[i]>p and c[i]<p and h[i]-p<=P["max_depth"]*A: ev=(-1,p,nm,h[i]); break
            if k==-1 and l[i]<p and c[i]>p and p-l[i]<=P["max_depth"]*A: ev=(1,p,nm,l[i]); break
        if ev is None or ts[i]<busy: i+=1; continue
        side,lvl,lname,ext=ev
        # prefer major name if multiple levels swept
        for p,k,nm in levels:
            if nm!="minor_swing" and ((side==-1 and k==1 and h[i]>p and c[i]<p) or (side==1 and k==-1 and l[i]<p and c[i]>p)): lname=nm
        # CHoCH: close beyond internal structure (extreme of 6 bars before sweep) within mss_window bars
        ref = l[i-6:i].min() if side==-1 else h[i-6:i].max()
        j=None
        for k2 in range(i+1,min(i+1+P["mss_window"],n)):
            if (side==-1 and h[k2]>ext) or (side==1 and l[k2]<ext): break
            if (side==-1 and c[k2]<ref) or (side==1 and c[k2]>ref): j=k2; break
        if j is None: i+=1; continue
        disp=abs(c[j]-o[j])/A
        # entry POI: FVG in leg i..j (3-bar gap), else OB (last opposite candle before move)
        poi=None
        for k3 in range(j,i+1,-1):
            if side==-1 and l[k3-2]>h[k3]: poi=("FVG_CE",(l[k3-2]+h[k3])/2); break
            if side==1 and h[k3-2]<l[k3]: poi=("FVG_CE",(h[k3-2]+l[k3])/2); break
        if poi is None:
            for k3 in range(j,i-1,-1):
                if side==-1 and c[k3]>o[k3]: poi=("OB_open",o[k3]); break
                if side==1 and c[k3]<o[k3]: poi=("OB_open",o[k3]); break
        if poi is None: poi=("MSS_close",c[j])
        etype,e=poi
        buf=P["sl_buf"]*A+SPREAD
        sl = ext + buf if side==-1 else ext - buf
        mode=P.get("entry","base"); E=None
        if mode in ("deep","deep_m1"):   # FVG 75% / OB 50% (deeper toward sweep)
            if etype=="FVG_CE":
                e=(e+ (ext if False else e))/2 if False else e
                # recompute: FVG edges around CE; 75% depth = CE moved half-way to far edge
                for k3 in range(j,i+1,-1):
                    if side==-1 and l[k3-2]>h[k3]: e=h[k3]+0.75*(l[k3-2]-h[k3]); break
                    if side==1 and h[k3-2]<l[k3]: e=l[k3]-0.75*(l[k3]-h[k3-2]); break
            elif etype=="OB_open":
                for k3 in range(j,i-1,-1):
                    if (side==-1 and c[k3]>o[k3]) or (side==1 and c[k3]<o[k3]): e=(h[k3]+l[k3])/2; break
            mode="m1_choch" if P.get("entry")=="deep_m1" else "limit"
        if mode in ("base","limit"):
            for k4 in range(j+1,min(j+1+P["expiry"],n)):
                if (side==-1 and h[k4]>=sl) or (side==1 and l[k4]<=sl): break
                if (side==-1 and h[k4]>=e) or (side==1 and l[k4]<=e): E=(k4,e,sl); break
        elif mode=="retest_reject":   # touch POI, then 5m bar closes back in trade direction -> market
            touched=False
            for k4 in range(j+1,min(j+1+P["expiry"],n-1)):
                if (side==-1 and h[k4]>=sl) or (side==1 and l[k4]<=sl): break
                if (side==-1 and h[k4]>=e) or (side==1 and l[k4]<=e): touched=True
                if touched and ((side==-1 and c[k4]<o[k4] and c[k4]<e) or (side==1 and c[k4]>o[k4] and c[k4]>e)):
                    E=(k4+1,o[k4+1],sl); break
        elif mode=="choch2":   # pullback after CHoCH, then close beyond the post-CHoCH extreme
            ex=l[j] if side==-1 else h[j]; pb=False
            for k4 in range(j+1,min(j+1+P["expiry"],n-1)):
                if (side==-1 and h[k4]>=sl) or (side==1 and l[k4]<=sl): break
                if (side==-1 and h[k4]>h[k4-1]) or (side==1 and l[k4]<l[k4-1]): pb=True
                if pb and ((side==-1 and c[k4]<ex) or (side==1 and c[k4]>ex)): E=(k4+1,o[k4+1],sl); break
                if not pb: ex=min(ex,l[k4]) if side==-1 else max(ex,h[k4])
        elif mode=="resweep":  # allow one re-test of sweep extreme (<=0.3ATR beyond); SL beyond re-test; enter on close back inside
            ext2=ext; retest=False
            for k4 in range(j+1,min(j+1+P["expiry"]*2,n-1)):
                if (side==-1 and h[k4]>ext+0.3*A) or (side==1 and l[k4]<ext-0.3*A): break
                if (side==-1 and h[k4]>=ext-0.1*A) or (side==1 and l[k4]<=ext+0.1*A):
                    retest=True; ext2=max(ext2,h[k4]) if side==-1 else min(ext2,l[k4])
                if retest and ((side==-1 and c[k4]<lvl and c[k4]<o[k4]) or (side==1 and c[k4]>lvl and c[k4]>o[k4])):
                    E=(k4+1,o[k4+1], ext2+buf if side==-1 else ext2-buf); break
        elif mode=="m1_choch":  # on POI touch, 1m CHoCH; SL beyond 1m swing since touch
            for k4 in range(j+1,min(j+1+P["expiry"],n)):
                if (side==-1 and h[k4]>=sl) or (side==1 and l[k4]<=sl): break
                if (side==-1 and h[k4]>=e) or (side==1 and l[k4]<=e):
                    a1=int(np.searchsorted(M1T,ts[k4])); sw1=None
                    for q in range(a1,min(a1+60,len(M1T)-1)):
                        if (side==-1 and M1H[q]>=sl) or (side==1 and M1L[q]<=sl): break
                        sw1=max(sw1 or -1e9,M1H[q]) if side==-1 else min(sw1 or 1e9,M1L[q])
                        if q-a1>=3:
                            ref1=M1L[q-3:q].min() if side==-1 else M1H[q-3:q].max()
                            if (side==-1 and M1C[q]<ref1) or (side==1 and M1C[q]>ref1):
                                sl1=sw1+buf if side==-1 else sw1-buf
                                k5=int(np.searchsorted(ts,M1T[q+1],side="right"))-1
                                E=(k5,M1C[q],sl1); break
                    break
        if E is None: i=j+1; continue
        fill,e,sl=E
        if fill>=n-1: break
        risk=abs(e-sl)
        if risk<P["min_sl"] or (side==-1 and sl<=e) or (side==1 and sl>=e): i=j+1; continue
        tp=e-side*-1*P["rr"]*risk if False else e+side*P["rr"]*risk
        mae=mfe=0.0; res=None; xk=None
        for k5 in range(fill,min(fill+P["hold"],n)):
            adv=(e-l[k5]) if side==1 else (h[k5]-e); fav=(h[k5]-e) if side==1 else (e-l[k5])
            if k5==fill: fav=max(0,(c[k5]-e)*side)   # fill bar: don't count prior extremes
            mae=max(mae,adv); mfe=max(mfe,fav)
            if adv>=risk: res=-1.0; xk=k5; break
            if fav>=P["rr"]*risk and k5>fill: res=P["rr"]; xk=k5; break
        if res is None: xk=min(fill+P["hold"],n)-1; res=side*(c[xk]-e)/risk
        R=res-SPREAD/risk
        post=None
        if res==-1.0:  # after SL: TP reached within 24h? or went 2R further against?
            post="neither"
            for k6 in range(xk+1,min(xk+289,n)):
                if (side==1 and h[k6]>=tp) or (side==-1 and l[k6]<=tp): post="reached_TP"; break
                if (side==1 and l[k6]<=sl-2*risk) or (side==-1 and h[k6]>=sl+2*risk): post="continued_against"; break
        tt=T[fill]; hr=tt.hour
        nxt=[abs(p-e) for p,k,nm in levels if (side==-1 and k==-1 and p<e) or (side==1 and k==1 and p>e)]
        nn=NEWS[np.searchsorted(NEWS,ts[fill])-1:np.searchsorted(NEWS,ts[fill])+1]
        rpos=(e-F["h1_rl"][i])/max(1e-9,F["h1_rh"][i]-F["h1_rl"][i])
        trades.append(dict(sig=int(i), time=tt, pkt_hour=(hr+5)%24, utc_hour=hr, dow=tt.day_name()[:3],
          session=("Asia" if hr<7 or hr>=22 else "London" if hr<12 else "NY" if hr<17 else "LateNY"),
          side="BUY" if side==1 else "SELL",
          with_d1=F["d1_up"][i]==(side==1), with_h4=F["h4_up"][i]==(side==1), with_h1=(F["h1_close"][i]>F["h1_ema50"][i])==(side==1),
          sweep=("major" if lname!="minor_swing" else "minor"), level=lname, depth_atr=abs(ext-lvl)/A,
          mss_age=j-i, disp_atr=disp, entry_type=etype, entry_from_sweep_atr=abs(e-ext)/A,
          sl_usd=risk, sl_atr=risk/A, range_pos=rpos, zone=("premium" if rpos>0.5 else "discount"),
          pd_ok=(rpos>0.5)==(side==-1), atr_r=F["h1_atr_r"][i], atr=A,
          news_min=min([abs(x-ts[fill])/60 for x in nn] or [9999]), fill_delay=fill-j,
          next_liq_r=(min(nxt)/risk if nxt else np.nan), mae_r=mae/risk, mfe_r=mfe/risk,
          bars_to_exit=xk-fill, R=R, outcome=("SL" if res==-1.0 else "TP" if res==P["rr"] else "TIME"),
          post_sl=post, entry=e, sl=sl, tp=tp, ext=ext, lvl=lvl, i_sweep=i, i_fill=fill, i_exit=xk))
        if P.get("one_at_a_time",True): busy=ts[xk]; i=xk+1
        else: i=fill+P.get("gap",1)
    return pd.DataFrame(trades), m5
