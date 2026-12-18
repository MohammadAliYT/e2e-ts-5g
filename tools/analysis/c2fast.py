#!/usr/bin/env python3
# False alarms with a good radio (notes/phase5-fast-reaction-2s.md section 3, "C2: 58 min"). Offline, no lab.
# Usage: python3 tools/analysis/c2fast.py [only runs before YYYYmmdd-HHMMSS]     (numbers of the note: 20261212-132200)
# C2 with shorter windows, on the recorded 1 s counters. Good: no limit that the UE1 rate exceeds on UE1's exit.
import csv,glob,os,re,sys
UNTIL = sys.argv[1] if len(sys.argv) > 1 else "99999999-999999"
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
rows=[r for r in csv.DictReader(open('results/core-exp/summary.csv')) if r['valid']=='yes' and r['dir'][-15:]<UNTIL and r['mode'] in('b0','static','edge')]
def rd(d):
    L=open(f"results/core-exp/{d}/counters.csv").read().split("\n"); h=L[0].split()
    return [dict(zip(h,map(float,x.split()))) for x in L[1:] if len(x.split())==len(h)]
def t0of(d): return float(re.search(r"t0=([\d.]+)",open(f"results/core-exp/{d}/kpi.txt").read())[1])
for w,N in ((3,2),(2,2),(2,1),(1,2),(1,1)):
    false=good=0; det=[]; worst=100
    for r in rows:
        d=r['dir']; x='b' if r['mode']=='edge' else 'a'; C=rd(d); t0=t0of(d)
        if f'cam_psa_{x}' not in C[0]: continue
        s=r['scenario']
        bad={'c2-central-full':[(20,62)] if x=='a' else [], 'c2-protect':[(20,42)] if x=='a' else [(70,102)],
             'c2-mixed':[(20,52)] if x=='a' else [(80,112)], 'c1-delay':[], 'c1-mild':[]}.get(s)
        if bad is None: continue
        st=0; first=None; 
        for i in range(w,len(C)):
            t=C[i]['t']-t0
            if t<5 or t>float(C[-1]['t'])-t0-8: continue
            sent=C[i][f'cam_psa_{x}']-C[i-w][f'cam_psa_{x}']; got=C[i][f'cam_ul_{x}']-C[i-w][f'cam_ul_{x}']
            if sent<33*w: st=0; continue
            sh=100*got/sent; isbad=any(a<=t-0 and t-w<=b+1 for a,b in bad)
            st=st+1 if sh<95 else 0
            if not isbad:
                good+=1; worst=min(worst,sh); false+= st==N
            elif st>=N and first is None: first=t; det.append(round(t-bad[0][0],1))
    print(f"C2 window {w} s x{N}: false full marks {false} in {good/60:.0f} min good (lowest share {worst:.1f} %), detection {min(det)}-{max(det)} s, n={len(det)}")
