#!/usr/bin/env python3
# Notes: phase 6 section 2 item 1, phase5-fast-reaction-2s.md section 4. Offline, no lab.
# Usage: [C1_WINDOWS=2] python3 -I tools/analysis/c1_on_ran.py <seconds of the reference: 10 for S1, S2, S4b; 20 for idle> <run folder>...
#   C1_WINDOWS: 3 (default) = the normal rule, 2 = the 2 s variant.
# Replay of core rule C1 (minimum rule or share rule) on irtt JSON of runs where the core path is constant.
# Every C1 hit is therefore caused by the radio, not by the core.
import json,sys,os,csv
def load(f):
    j=json.load(open(f)); rt=j["round_trips"]; out=[]
    for r in rt:
        t=r["timestamps"]["client"]["send"]["wall"]/1e9
        l=r["lost"]
        d=r.get("delay",{})
        ok = l in (False,"false")
        out.append((t,d["send"]/1e6 if ok and "send" in d else None,d["receive"]/1e6 if ok and "receive" in d else None))
    return out
def replay(p,cal,windows=3):
    t0=p[0][0]; end=p[-1][0]-t0
    c=[x for x in p if x[0]-t0<cal and x[1] is not None]
    ru=min(x[1] for x in c); rd=min(x[2] for x in c)
    n=int(end); w=[[] for _ in range(n+1)]
    for x in p: w[int(x[0]-t0)].append(x)
    st=0;c3=0;flag=0;parts={"share":0,"dl":0,"ul":0};mv=None;c3m=None
    for k in range(int(cal),n):
        a=w[k]; g=[x for x in a if x[1] is not None]
        c3=c3+1 if len(g)<50 else 0
        if c3>=2 and c3m is None: c3m=k+1
        why=[]
        if a:
            s=min(sum(x[1]<=10 for x in g),sum(x[2]<=10 for x in g))/len(a)*100
            if s<50: why.append("share")
        if g and min(x[2] for x in g)>rd+1: why.append("dl")
        u=[x[1] for q in w[max(0,k-4):k+1] for x in q if x[1] is not None]
        if u and min(u)>ru+3: why.append("ul")
        for y in why: parts[y]+=1
        flag+=bool(why); st=st+1 if why else 0
        if st>=windows and mv is None: mv=k+1
    return ru,rd,n-int(cal),flag,parts,mv,c3m
for d in (sys.argv[2:] if __name__=="__main__" else []):
    f=d+"/irtt.json"
    if not os.path.exists(f):
        c=[x for x in os.listdir(d) if x.startswith("robot") and x.endswith(".json")]
        if not c: continue
        f=d+"/"+c[0]
    try: r=replay(load(f),float(sys.argv[1]),int(os.environ.get("C1_WINDOWS","3")))
    except Exception as e: print(os.path.basename(d),"ERR",repr(e)); continue
    print(f"{os.path.basename(d):34s} ref {r[0]:.2f}/{r[1]:.2f} win {r[2]:3d} flagged {r[3]:3d} {r[4]} C1 move at {r[5]} C3 at {r[6]}")
