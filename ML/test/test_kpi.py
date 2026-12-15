#!/usr/bin/env python3
"""Check of ML/dataset/kpi.py: for each valid run, the share of good seconds must equal both_ok_pct of
results/joint/summary.csv (written by Joint/exp/joint_eval.py). Offline, no lab.

  test_kpi.py [summary.csv]      prints one line per difference and "N runs, M differ"; exit 1 if a run differs
"""
import csv
import os
import sys

ML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ML)
from dataset import kpi                 # noqa: E402
from dataset.run import Run, num        # noqa: E402

TOL = 0.051     # summary.csv has 1 decimal


def main():
    summary = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ML, "..", "results", "joint", "summary.csv")
    base = os.path.dirname(summary)
    n = bad = 0
    for s in csv.DictReader(open(summary)):
        if s["valid"] != "yes" or num(s["both_ok_pct"]) is None:
            continue
        sec = kpi.seconds(Run(os.path.join(base, s["dir"])))
        mine = 100 * sum(x["both_ok"] for x in sec) / len(sec) if sec else None
        n += 1
        if mine is None or abs(mine - float(s["both_ok_pct"])) > TOL:
            bad += 1
            print(f"DIFF {s['dir']}: summary {s['both_ok_pct']}, kpi.py {mine}")
    print(f"{n} runs, {bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
