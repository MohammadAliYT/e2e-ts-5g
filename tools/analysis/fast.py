#!/usr/bin/env python3
# False alarms with a good radio (notes/phase5-fast-reaction-2s.md section 3, "C1: 51 min"). Offline, no lab.
# Usage: python3 tools/analysis/fast.py [only runs before YYYYmmdd-HHMMSS]     (numbers of the note: 20261212-132200)
# C1 (minimum rule) with other window lengths and streaks. False moves: static runs (UE2 on PSA-B, always good).
# Detection: b0 runs, first step that hits PSA-A at 20 s.
import sys,os,csv,glob,re,json
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from c1_on_ran import load
UNTIL = sys.argv[1] if len(sys.argv) > 1 else "99999999-999999"
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
rows=[r for r in csv.DictReader(open('results/core-exp/summary.csv')) if r['valid']=='yes']
for f in glob.glob('results/core-exp/summary-old-*.csv'): rows+=[r for r in csv.DictReader(open(f)) if r['valid']=='yes']
seen=set(); R=[]
for r in rows:
    if r['dir'][-15:]>=UNTIL or r['dir'] in seen or r['scenario'] not in ('c1-delay','c1-mild','c2-mixed','c2-protect','c2-central-full','e-long','e-bursty'): continue
    if 'disable-blind' in open(f"results/core-exp/{r['dir']}/settings.txt").read(): continue
    seen.add(r['dir']); R.append(r)
def t0of(d):
    m=re.search(r"t0=([\d.]+)",open(f"results/core-exp/{d}/kpi.txt").read()); return float(m[1])
D={}
for r in R:
    if r['mode'] not in('static','b0'): continue
    g=glob.glob(f"results/core-exp/{r['dir']}/robot*.json")
    if g: D[r['dir']]=(r,load(g[0]),t0of(r['dir']))
print("static runs",sum(v[0]['mode']=='static' for v in D.values()),"b0 runs",sum(v[0]['mode']=='b0' for v in D.values()))
def flags(p,t0,W):
    c=[x for x in p if x[0]<t0+20 and x[1] is not None]; ru=min(x[1] for x in c); rd=min(x[2] for x in c)
    # a packet counts when its reply arrives: use send time + rtt (approx. send + UL + DL)
    q=[(x[0]+((x[1]+x[2])/1e3 if x[1] is not None else 0),x[1],x[2]) for x in p]; q.sort()
    end=q[-1][0]; out=[]; n=int((end-t0)/W); B=[[] for _ in range(n+1)]
    for x in q:
        k=int((x[0]-t0)/W)
        if 0<=k<=n: B[k].append(x)
    K=max(1,round(5/W))
    for k in range(int(20/W),n):
        a=B[k]
        if len(a)<0.5*W*100: out.append(((k+1)*W,True)); continue
        s=min(sum(x[1] is not None and x[1]<=10 for x in a),sum(x[2] is not None and x[2]<=10 for x in a))/len(a)
        dm=min((x[2] for x in a if x[2] is not None),default=99)
        um=min((x[1] for b in B[max(0,k-K+1):k+1] for x in b if x[1] is not None),default=99)
        out.append(((k+1)*W,s<.5 or dm>rd+1 or um>ru+3))
    return out
def events(fl,N):
    st=0;ev=[]
    for t,f in fl:
        st=st+1 if f else 0
        if st==N: ev.append(t)
    return ev
tot_s=0
for W,Ns in ((1,(1,2,3)),(.5,(2,3,4,5,6)),(.25,(4,6,8))):
    F={d:flags(v[1],v[2],W) for d,v in D.items()}
    for N in Ns:
        fm=sum(len(events(F[d],N)) for d,v in D.items() if v[0]['mode']=='static')
        mn=sum(len(F[d])*W for d,v in D.items() if v[0]['mode']=='static')/60
        det={}
        for d,v in D.items():
            if v[0]['mode']!='b0': continue
            e=[t for t in events(F[d],N) if t>20]
            if v[0]['scenario'] in('e-bursty',): continue
            det.setdefault(v[0]['scenario'],[]).append(round(e[0]-20,2) if e else None)
        a=[x for k in det.values() for x in k if x is not None]
        print(f"W {W:4} s x{N}: false moves {fm} in {mn:.0f} min | detection max {max(a)} "+" ".join(f"{k}:{min(x for x in v if x is not None)}-{max(x for x in v if x is not None)}" for k,v in det.items()))
