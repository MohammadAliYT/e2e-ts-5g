#!/usr/bin/env python3
"""Lost seconds of the both-good KPI, by part and by time since the last event / move. Same per-second rule as joint_eval.kpis.
Tests 6 to 10 of the batch of 14 and 15 Dec (notes/phase7-ml-controller.md section 4). Offline, no lab.
Usage: python3 -B tools/analysis/badsec.py joint-new     Expected: 25 runs, all 3838, bad 220"""
import sys, csv, collections, os
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "Joint", "exp"))
import joint_eval as J
os.chdir(os.path.join(ROOT, "results", "joint"))
runs = [r for r in csv.DictReader(open("summary.csv")) if r["valid"] == "yes" and r["mode"] == sys.argv[1]
        and "2026-12-14T12" <= r["time"] < "2026-12-15T10" and r["scenario"][:2] in ("t6","t7","t8","t9","t1") and r["scenario"].startswith(("t6","t7","t8","t9","t10"))]
tot = collections.Counter(); per = collections.defaultdict(collections.Counter)
for s in runs:
    run = J.Run(s["dir"])
    sent = [(r["timestamps"]["client"]["send"]["wall"]/1e9, r.get("delay", {})) for r in run.trips]
    sent = [(t, d.get("send", 1e12)/1e6, d.get("receive", 1e12)/1e6) for t, d in sent if run.inside(t)]
    ev = sorted(J.num(e["t_real"]) for e in run.events if J.num(e["t_real"]))
    mv = sorted(m["t"] for m in J.all_moves(run))
    rows = [r for r in run.cnt if r["t"] is not None and run.t0 <= r["t"] <= run.tend]
    dn = ("cam_ul_a", "cam_ul_b")
    first = next((i+1 for i,(a,b) in enumerate(zip(rows, rows[1:])) if (J.diff(a,b,dn) or 0) > 0), None)
    j = 0
    for x, y in zip(rows[first:], rows[first+1:]):
        while j < len(sent) and sent[j][0] < x["t"]: j += 1
        k = j
        while k < len(sent) and sent[k][0] < y["t"]: k += 1
        sel, got = sent[j:k], J.diff(x, y, dn)
        if not sel or got is None: continue
        ul = 100*sum(a[1] <= 10 for a in sel)/len(sel) >= 50
        dl = 100*sum(a[2] <= 10 for a in sel)/len(sel) >= 50
        l1 = 100*(1 - got/J.planned_packets(run, x["t"], y["t"])) < 5
        tot["all"] += 1; per[s["scenario"]]["all"] += 1
        if ul and dl and l1: continue
        part = "+".join(p for p, ok in (("UE2-UL", ul), ("UE2-DL", dl), ("UE1-loss", l1)) if not ok)
        te = max([e for e in ev if e <= y["t"]], default=None)
        tm = max([m for m in mv if m <= y["t"]], default=None)
        # moved after the last event? then the second is after the reaction
        if tm is not None and y["t"] - tm <= 3 and (te is None or tm >= te):
            cls = "<=3 s after a move (move outage)"
        elif te is not None and y["t"] - te <= 10 and (tm is None or tm < te):
            cls = "event, no move yet (reaction time)"
        elif te is not None and y["t"] - te <= 10:
            cls = "event, after move >3 s"
        else:
            cls = "no event or move in 10 s (lab floor)"
        tot["bad"] += 1; tot[cls] += 1; tot["part " + part] += 1
        per[s["scenario"]]["bad"] += 1; per[s["scenario"]][cls] += 1
print(len(runs), "runs", dict(tot))
for sc, c in sorted(per.items()):
    print(sc, f"bad {c['bad']}/{c['all']} =", f"{100*c['bad']/c['all']:.1f} %", {k: v for k, v in c.items() if k not in ("all", "bad")})
