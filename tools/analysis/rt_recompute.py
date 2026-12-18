#!/usr/bin/env python3
# Change of the rt window on 6 Dec (notes/ran-ts-test-plan.md item 27, notes/ran-ts-comparison.md section 4). Offline, no lab.
# Usage: python3 -I tools/analysis/rt_recompute.py     Same check with the shell code of the runner: rt_replay.sh
# Read-only: recompute the rt check of every scenario run of 5-6 Dec with the new rule
# (only rt values whose 10 s interval ends at or before the timeline end).
import csv, os, re, glob, collections, datetime as dt
base = os.path.join(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."), "results", "scenario")
rows = [r for r in csv.DictReader(open(os.path.join(base, "summary.csv"))) if r["dir"][-15:-7] in ("20261205", "20261206")]
def t0_of(run):
    for l in open(os.path.join(run, "ping1.txt"), errors="ignore"):
        m = re.match(r"\[(\d+\.\d+)\].*icmp_seq=(\d+).*time=([\d.]+) ms", l)
        if m:
            return float(m.group(1)) - (int(m.group(2)) - 1) * 0.2 - float(m.group(3)) / 1000 + 1.0
    return None
def t_end_of(run, scen):
    f = os.path.join(run, scen + ".txt")
    for l in open(f):
        p = l.split("#")[0].split()
        if len(p) == 2 and p[1] == "end":
            return float(p[0])
    return None
agg = collections.OrderedDict(); notes = collections.Counter()
for r in rows:
    k = (r["scenario"], r["mode"]); a = agg.setdefault(k, [0, 0, 0])
    a[0] += 1
    old = r["valid"] == "yes"; new = old
    if r["why"].startswith("rt ") or old:
        run = os.path.join(base, r["dir"])
        t0 = t0_of(run); te = t_end_of(run, r["scenario"])
        if t0 is None or te is None:
            notes["no t0 or end: kept old"] += 1
        else:
            day = dt.datetime.strptime(r["dir"][-15:-7], "%Y%m%d").date()
            vals = []
            for l in open(os.path.join(run, "rt.txt")):
                m = re.match(r"(\d\d:\d\d:\d\d\.\d+) \[hub\] rt ([\d.]+)", l)
                if not m: continue
                ts = dt.datetime.combine(day, dt.time.fromisoformat(m.group(1))).timestamp()
                if ts <= t0 + te: vals.append(float(m.group(2)))
            rtok = bool(vals) and min(vals) >= 0.98
            other_bad = bool(re.search(r"drops|end |handovers", r["why"])) and False  # expect failures do not make a run invalid
            if old: new = rtok
            else: new = rtok  # invalid only because of rt (why starts with "rt ")
            if old and not new: notes["valid -> invalid"] += 1
            if not old and new: notes["invalid -> valid"] += 1
    a[1] += old; a[2] += new
print("scenario mode | runs | valid old rule | valid new rule")
for (s, m), (n, o, nw) in agg.items():
    print(f"{s:4} {m:11} | {n:3} | {o:3} | {nw:3}")
print(dict(notes))
