#!/usr/bin/env python3
# URLLC flow of UE2 in the RAN runs (notes/ran-ts-comparison.md section 8). Offline, no lab.
# Usage: python3 -I tools/analysis/irtt_pool.py
# Pool irtt.json of the runs of batch 6dec-irtt per scenario and mode. valid = summary.csv valid.
# Miss = lost or one-way delay > 9 ms (tools/irtt-summary.py rule). p99 over all sent packets (lost = +inf).
import csv, json, os, collections, math
os.chdir(os.path.join(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."), "results", "scenario"))
rows = [r for r in csv.DictReader(open("summary.csv")) if r["dir"][-15:] >= "20261206-1215"]
g = collections.OrderedDict()
for r in rows:
    f = os.path.join(r["dir"], "irtt.json")
    k = (r["scenario"], r["mode"], r["valid"])
    a = g.setdefault(k, {"runs": 0, "noirtt": 0, "ul": [], "dl": []})
    a["runs"] += 1
    if not os.path.exists(f):
        a["noirtt"] += 1; continue
    for t in json.load(open(f))["round_trips"]:
        d = t.get("delay", {})
        a["ul"].append(d["send"] / 1e6 if "send" in d else math.inf)
        a["dl"].append(d["receive"] / 1e6 if "receive" in d else math.inf)
def q(v, p): v = sorted(v); return v[min(len(v) - 1, int(p * len(v)))]
print("scen mode valid | runs (no irtt) | packets | lost % | UL miss % p99 ms | DL miss % p99 ms")
for (s, m, v), a in g.items():
    n = len(a["ul"])
    if not n:
        print(f"{s} {m} {v} | {a['runs']} ({a['noirtt']}) | 0"); continue
    lost = sum(math.isinf(x) for x in a["ul"])
    um = sum(x > 9 for x in a["ul"]) / n * 100; dm = sum(x > 9 for x in a["dl"]) / n * 100
    print(f"{s:4} {m:6} {v:3} | {a['runs']} ({a['noirtt']}) | {n:6} | {lost / n * 100:5.2f} | {um:5.1f} {q(a['ul'], .99):7.1f} | {dm:5.1f} {q(a['dl'], .99):7.1f}")
