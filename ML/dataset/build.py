#!/usr/bin/env python3
"""Build the training table from the run folders of the joint runner. Offline, Python 3 standard library only.

  build.py <out.csv> [summary.csv] [--jobs=N] [--runs=FILE]

Reads each valid run (valid=yes) of summary.csv (default results/joint/summary.csv). One row per UE and second.
--runs=FILE: only the runs in FILE, in the order of FILE (one folder name per line, '#' = comment). Without it a later build has
more runs than an older table. ML/dataset/table-0216-runs.txt = the 550 runs of model-0216.
Columns:
  meta_*    run, scenario, mode, git, sec (epoch s), sec_rel (s since the start). Only for the split and the analysis.
            Never an input (a model must not learn the clock or the run).
  y_*       answers. Never an input.
    y_bad_now    the UE is bad in this second (dataset/kpi.py)
    y_bad_next   the UE is bad in at least one of the next HORIZON seconds (target A). Empty if a second is missing
    y_onset      y_bad_now = 0 and y_bad_next = 1: the start of a problem (what an early warning must find)
    y_cause      none, radio, core or both (dataset/cause.py, target B)
  all other columns: inputs (dataset/features.py)
"""
import csv
import multiprocessing
import os
import sys

ML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ML)
from dataset import cause, kpi                  # noqa: E402
from dataset.features import Features           # noqa: E402
from dataset.run import Run                     # noqa: E402

HORIZON = 3


def rows_of(path):
    run = Run(path)
    secs = {s["sec"]: s for s in kpi.seconds(run)}
    if not secs:
        return []
    fe, start, out = Features(run), cause.start_values(run), []
    for sec in sorted(secs):
        for ue in (1, 2):
            bad = f"ue{ue}_bad"
            nxt = [secs.get(sec + k) for k in range(1, HORIZON + 1)]
            y_next = None if None in nxt else int(any(s[bad] for s in nxt))
            row = {"meta_run": run.name, "meta_scenario": run.scenario, "meta_mode": run.mode,
                   "meta_git": run.set.get("git", ""), "meta_sec": sec, "meta_sec_rel": round(sec - run.t0, 1),
                   "y_bad_now": int(secs[sec][bad]), "y_bad_next": y_next,
                   "y_onset": None if y_next is None else int(not secs[sec][bad] and y_next)}
            f = fe.row(ue, sec)
            row["y_cause"] = cause.cause(run, sec, ue, f["du"], fe.serving_psa(ue, sec), fe.serving_psa(1, sec), start)
            row.update(f)
            out.append(row)
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    jobs = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--jobs=")), "4"))
    if not args:
        print(__doc__)
        return 2
    out = args[0]
    summary = args[1] if len(args) > 1 else os.path.join(ML, "..", "results", "joint", "summary.csv")
    base = os.path.dirname(os.path.abspath(summary))
    names = [s["dir"] for s in csv.DictReader(open(summary)) if s["valid"] == "yes"]
    listed = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--runs=")), None)
    if listed:
        want = [w for w in (line.split("#")[0].strip() for line in open(listed)) if w]
        bad = sorted(set(want) - set(names))
        if bad:
            sys.exit(f"{listed}: {len(bad)} runs are not valid runs of {summary}, first: {bad[0]}")
        names = want
    runs = [os.path.join(base, n) for n in names]
    with multiprocessing.Pool(jobs) as p:
        parts = p.map(rows_of, runs)
    rows = [r for part in parts for r in part]
    cols = list(rows[0])
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: "" if r.get(k) is None else r[k] for k in cols})
    print(f"{len(runs)} runs, {len(rows)} rows, {len(cols)} columns -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
