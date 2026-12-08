import pandas as pd, numpy as np, hf_engine as H
from zoneinfo import ZoneInfo
SPLIT=pd.Timestamp("2026-08-04",tz="UTC"); START=pd.Timestamp("2026-05-04",tz="UTC"); COST=0.30
m5,f,_=H.build('2026-05-04','2026-11-05'); T=m5.index; o,h,l,c=[m5[k].values for k in ["open","high","low","close"]]; n=len(T)
A=f.h1_atr.values; D1=f.d1_up.values; H4=f.h4_up.values
ema20=m5.close.ewm(span=20).mean().values
def sim(sig, rr):
    """sig: list of (k, side, entry, risk) ; entry at bar k (limit filled / market at open). returns DataFrame"""
    out=[]
    for k,side,e,risk in sig:
        if risk<1.0 or k>=n-2: continue
        sl=e-side*risk; tp=e+side*rr*risk; res=None
        for j in range(k,min(k+288,n)):
            if (side==1 and l[j]<=sl) or (side==-1 and h[j]>=sl): res=-1.0; break
            if j>k and ((side==1 and h[j]>=tp) or (side==-1 and l[j]<=tp)): res=rr; break
        if res is None: res=side*(c[j]-e)/risk
        out.append((T[k],side,res-COST/risk))
    return pd.DataFrame(out,columns=["time","side","R"])
days=pd.Series(T[T>=START].normalize().unique()); nA=(days<SPLIT).sum(); nB=(days>=SPLIT).sum()
def st(x,nd):
    if len(x)==0: return "n=0"
    w=x.R[x.R>0].sum(); lo=-x.R[x.R<0].sum(); eq=x.R.cumsum(); dd=(eq.cummax()-eq).max()
    return f"{len(x)/nd:4.1f}/d WR={100*(x.R>0).mean():4.1f}% R={x.R.sum():+6.1f} PF={w/lo if lo else 99:.2f} DD={dd:4.1f}"
def report(name,sig):
    sig=[s for s in sig if T[s[0]]>=START]
    for rr in (1.0,1.5,2.0):
        t=sim(sig,rr); print(f"{name:26s} RR1:{rr:<3} A {st(t[t.time<SPLIT],nA)} | B {st(t[t.time>=SPLIT],nB)}")
idx={t:i for i,t in enumerate(T)}
# ---- reference: base sweep->CHoCH reversal (same entries/SL as forensics base)
b=pd.read_pickle("trades_g12.pkl")
base=[(int(r.i_fill),1 if r.side=="BUY" else -1,r.entry,r.sl_usd) for r in b.itertuples()]
# (A) random-direction baseline & opposite direction, same time & SL
rng=np.random.default_rng(7)
rand=[(k,int(rng.choice([-1,1])),e,rk) for k,s,e,rk in base]
opp=[(k,-s,e,rk) for k,s,e,rk in base]
# (1) sweep-continuation: only counter-trend base signals, traded WITH D1&H4 trend (opposite side)
cont=[(k,-s,e,rk) for (k,s,e,rk),r in zip(base,b.itertuples()) if (not r.with_d1) and (not r.with_h4)]
# (2) opening-range breakout + retest (London 08:00 & NY 09:30 local, 30-min range)
def orb(tz,hh,mm):
    sig=[]; loc=T.tz_convert(ZoneInfo(tz))
    starts=np.where((loc.hour==hh)&(loc.minute==mm))[0]
    for s0 in starts:
        if s0+6>=n: continue
        rh=h[s0:s0+6].max(); rl=l[s0:s0+6].min(); rngw=rh-rl; side=0
        for k in range(s0+6,min(s0+6+36,n-1)):          # breakout within 3h
            if side==0:
                if c[k]>rh: side=1
                elif c[k]<rl: side=-1
                continue
            edge=rh if side==1 else rl
            if (side==1 and l[k]<=edge) or (side==-1 and h[k]>=edge):   # retest -> limit at edge
                risk=max(rngw*0.5,0.3*A[k]); sig.append((k,side,edge,risk)); break
    return sig
# (3) Asian range (00-07 UTC) at London 07-10 UTC: breakout (close beyond) and fade (sweep then close back inside)
def asian(mode):
    sig=[]
    for d in pd.Series(T.normalize()).unique():
        a=np.where((T>=d)&(T<d+pd.Timedelta("7h")))[0]; w=np.where((T>=d+pd.Timedelta("7h"))&(T<d+pd.Timedelta("10h")))[0]
        if len(a)<60 or len(w)<10: continue
        ah,al=h[a].max(),l[a].min()
        for k in w[:-1]:
            if mode=="break":
                if c[k]>ah: sig.append((k+1,1,o[k+1],max(c[k]-al,0)*0.5 if False else max(0.5*A[k],c[k]-ah+0.2*A[k]))); break
                if c[k]<al: sig.append((k+1,-1,o[k+1],max(0.5*A[k],al-c[k]+0.2*A[k]))); break
            else:
                if h[k]>ah and c[k]<ah: sig.append((k+1,-1,o[k+1],h[k]-o[k+1]+0.1*A[k]+COST)); break
                if l[k]<al and c[k]>al: sig.append((k+1,1,o[k+1],o[k+1]-l[k]+0.1*A[k]+COST)); break
    return sig
# (4) trend pullback to M5 EMA20 in D1&H4 trend, 5m confirmation close beyond prior high/low
def pullback():
    sig=[]; k=300
    while k<n-2:
        up=D1[k]==1 and H4[k]==1; dn=D1[k]==0 and H4[k]==0
        if up and l[k]<=ema20[k] and c[k]>ema20[k] and c[k]>h[k-1]:
            sw=l[k-6:k+1].min(); sig.append((k+1,1,o[k+1],o[k+1]-sw+0.1*A[k]+COST)); k+=12; continue
        if dn and h[k]>=ema20[k] and c[k]<ema20[k] and c[k]<l[k-1]:
            sw=h[k-6:k+1].max(); sig.append((k+1,-1,o[k+1],sw-o[k+1]+0.1*A[k]+COST)); k+=12; continue
        k+=1
    return sig
F={"0 base sweep->CHoCH":base,"A random direction":rand,"A opposite direction":opp,"1 sweep-continuation":cont,
   "2a London ORB retest":orb("Europe/London",8,0),"2b NY ORB retest":orb("America/New_York",9,30),
   "3a Asian breakout @London":asian("break"),"3b Asian fade @London":asian("fade"),"4 trend pullback EMA20":pullback()}
F["5 combo 2a+2b+3b+4"]=F["2a London ORB retest"]+F["2b NY ORB retest"]+F["3b Asian fade @London"]+F["4 trend pullback EMA20"]
for k,v in F.items(): report(k,v); print()
