#!/usr/bin/env python3
"""Tables of a batch of joint runs (notes/phase6-joint-controller.md sections 5.1 to 5.3) from results/joint/summary.csv.
Offline, no lab, standard library only.
Usage: python3 -I tools/analysis/joint_tables.py <section: 5.1, 5.2 or 5.3>
       python3 -I tools/analysis/joint_tables.py <from> <to>      (start of the run folder, YYYYmmdd-HHMMSS, both included)
Group: timeline and mode; with CORE_ENV of settings.txt (a rule switched off) the group name is mode+CORE_ENV.
Only valid runs go into the KPIs. Mean of the timelines = mean of the timeline means, so each timeline has the same weight."""
import collections
import csv
import os
import statistics as st
import sys

BATCH = {"5.1": ("20261214-170800", "20261215-073300"), "5.2": ("20261216-233200", "20261217-121200"),
         "5.3": ("20261217-123600", "20261218-092200")}
KPI = ["both_ok_pct", "ue2_ul_in10", "ue2_dl_in10", "ue2_outage_ms", "ue1_loss_pct"]
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "joint")


def settings(run):
    try:
        with open(os.path.join(BASE, run, "settings.txt")) as f:
            return dict(x.rstrip("\n").split("=", 1) for x in f if "=" in x)
    except OSError:
        return {}


def vals(runs, k):
    return [float(r[k]) for r in runs if r[k] not in ("", "-")]


def main():
    a = sys.argv[1:]
    if len(a) == 1 and a[0] in BATCH:
        lo, hi = BATCH[a[0]]
    elif len(a) == 2:
        lo, hi = a
    else:
        sys.exit(__doc__)
    with open(os.path.join(BASE, "summary.csv")) as f:
        rows = [r for r in csv.DictReader(f) if lo <= r["dir"][-15:] <= hi]
    g, programs, every = collections.defaultdict(list), collections.Counter(), collections.Counter()
    for r in rows:
        s = settings(r["dir"])
        r["group"] = r["mode"] + ("+" + s["CORE_ENV"] if s.get("CORE_ENV") else "")
        programs[(s.get("git", "?"), "SRB1_LIMIT_MS=" + s.get("SRB1_LIMIT_MS", "?"), "UE_FIX=" + s.get("UE_FIX", "?"))] += 1
        every[r["group"]] += 1
        if r["valid"] == "yes":
            g[(r["scenario"], r["group"])].append(r)
    print(f"{len(rows)} runs, {sum(r['valid'] == 'yes' for r in rows)} valid")
    for p, n in programs.most_common():
        print(f"  {n} runs: {', '.join(p)}")
    order = ["none", "ran", "core", "both", "joint", "joint-new", "joint-new-a2", "joint-ml", "joint-ml-a2"]
    modes = [m for m in order if m in every] + sorted(m for m in every if m not in order)
    tests = sorted({s for s, _ in g})
    print("  valid runs per mode: " + ", ".join(f"{m} {sum(len(g[(t, m)]) for t in tests)} of {every[m]}" for m in modes))
    print("\nboth UEs good, %: mean | median (lowest to highest), n = valid runs")
    for t in tests:
        print(t)
        for m in modes:
            v = vals(g[(t, m)], "both_ok_pct")
            if v:
                print(f"  {m:28} {st.mean(v):5.1f} | {st.median(v):5.1f} ({min(v):.1f} to {max(v):.1f}) n {len(v)}")
    print("\nmean of the timelines (only timelines that all modes without CORE_ENV have)")
    plain = [m for m in modes if "+" not in m]
    full = [t for t in tests if all(g[(t, m)] for m in plain)]
    print(f"  {len(full)} timelines")
    for m in plain:
        means = {k: st.mean(st.mean(vals(g[(t, m)], k)) for t in full) for k in KPI}
        med = st.mean(st.median(vals(g[(t, m)], "both_ok_pct")) for t in full)
        runs = [r for t in full for r in g[(t, m)]]
        psa = sum(int(r["ue1_exit_moves"]) + int(r["ue2_exit_moves"]) for r in runs) / len(runs)
        lost = sum(r["ue1_link_lost"] != "0" or r["ue2_link_lost"] != "0" for r in runs)
        print(f"  {m:13} " + " ".join(f"{k} {means[k]:.2f}" for k in KPI)
              + f" | both good, mean of the medians {med:.1f} | PSA changes per run {psa:.1f} | runs with a lost link {lost} of {len(runs)}")
    if "joint-new" in plain:
        print("\ndifference to joint-new, timeline means")
        for m in plain:
            if m != "joint-new":
                d = [st.mean(vals(g[(t, "joint-new")], "both_ok_pct")) - st.mean(vals(g[(t, m)], "both_ok_pct")) for t in full]
                print(f"  joint-new - {m:13} {st.mean(d):+.2f} points, joint-new better in {sum(x > 0 for x in d)} of {len(d)}")
    sd = [st.stdev(vals(v, "both_ok_pct")) for v in g.values() if len(v) > 1]
    print(f"\nmedian standard deviation in one timeline and mode: {st.median(sd):.1f} points")
    why = collections.Counter(r["why"][:60] for r in rows if r["valid"] != "yes")
    print("causes of the invalid runs (first 60 characters):")
    for w, n in why.most_common():
        print(f"  {n:3}  {w}")


main()
