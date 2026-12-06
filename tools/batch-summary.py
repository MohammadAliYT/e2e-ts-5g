#!/usr/bin/env python3
# Batch summary: one line per scenario and mode from results/scenario/summary.csv, valid runs only in the values,
# plus the mean UL and DL throughput per UE in the traffic window (from ctrl.csv, as in tools/s3-summary.py:
# from 5 s after the first second with traffic, sum of both UEs > 1 Mbit/s, to the last such second; a lost UE
# has no row there and counts 0).
# Columns: tried / valid runs, results (PASS/FAIL, "-" = no expect line for this mode), handovers, drops,
# longest ping gap (s), end DU per run (ue1-ue2), mean UL/DL Mbit/s per UE, why runs were invalid.
# Usage: python3 -I tools/batch-summary.py [first run time, e.g. 20261205-1324] [scenario ...]
import csv, collections, os, statistics, sys

base = "results/scenario"
since = sys.argv[1] if len(sys.argv) > 1 else ""
only = set(sys.argv[2:])


def thp(d):
    per_t = {}
    try:
        rows = csv.DictReader(open(os.path.join(base, d, "ctrl.csv")))
        for r in rows:
            if r["cu_ue_id"] not in ("1", "2") or r["ul_mbps"] == "":
                continue
            per_t.setdefault(int(r["t_unix"]), {})[r["cu_ue_id"]] = (float(r["ul_mbps"]), float(r["dl_mbps"] or 0))
    except (OSError, KeyError, ValueError):
        return None
    on = [t for t in sorted(per_t) if sum(v[0] + v[1] for v in per_t[t].values()) > 1.0]
    if len(on) < 6:
        return None
    win = range(on[0] + 5, on[-1] + 1)
    return {(ue, k): statistics.mean(per_t.get(t, {}).get(ue, (0.0, 0.0))[k] for t in win)
            for ue in ("1", "2") for k in (0, 1)}


groups = collections.OrderedDict()
for r in csv.DictReader(open(os.path.join(base, "summary.csv"))):
    if r["dir"][-15:] < since or (only and r["scenario"] not in only):
        continue
    groups.setdefault((r["scenario"], r["mode"]), []).append(r)

for (s, m), rs in groups.items():
    v = [r for r in rs if r["valid"] == "yes"]
    col = lambda c: " ".join(r[c] for r in v)
    t = [x for x in (thp(r["dir"]) for r in v) if x]
    mean = lambda ue, k: f"{statistics.mean(x[(ue, k)] for x in t):4.1f}" if t else "   -"
    print(f"{s:4} {m:11} | {len(rs)} tried {len(v)} valid | {','.join(r['result'] for r in v)}")
    print(f"     handovers {col('ue1_ho')} / {col('ue2_ho')} | drops {col('ue1_drops')} / {col('ue2_drops')}"
          f" | gap s {col('ue1_gap_s')} / {col('ue2_gap_s')}")
    print(f"     end {' '.join(r['ue1_end'] + '-' + r['ue2_end'] for r in v)}"
          f" | UL Mbit/s ue1 {mean('1', 0)} ue2 {mean('2', 0)} | DL Mbit/s ue1 {mean('1', 1)} ue2 {mean('2', 1)}")
    bad = [r["why"] for r in rs if r["valid"] != "yes"]
    if bad:
        print(f"     invalid: {'; '.join(bad)}")
