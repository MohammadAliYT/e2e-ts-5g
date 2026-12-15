#!/usr/bin/env python3
"""After a shadow run: are the live inputs and forecasts the same as offline? Needs ML/.venv (for the model).

  ML/.venv/bin/python ML/live/parity.py <run dir> [<shadow dir>] [--model ML/data/model]

<run dir>: the finished run (results/joint/<run>), read offline as in training (dataset/run.py). <shadow dir>: default
ML/data/shadow/<run name>. A replay (ML/live/replay_files.py) has replay.json with the shift of the seconds.
Prints for each input the share of rows in which live and offline differ, the agreement of the forecasts, and the time
of the forecasts (late_ms > 0: later than the decision of the controller at T + 0.3 s).
"""
import argparse
import csv
import json
import math
import os
import sys

ML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ML)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataset.features import Features          # noqa: E402
from dataset.run import Run, num               # noqa: E402
from shadow import Model                       # noqa: E402


def _rows(path):
    """Rows with the right number of fields and a whole-number sec and ue; and the count of the other rows."""
    out, bad = [], 0
    with open(path) as f:
        rd = csv.reader(f)
        head = next(rd)
        for v in rd:
            if len(v) == len(head) and v[0].isdigit() and v[1] in ("1", "2"):
                out.append(dict(zip(head, v)))
            else:
                bad += 1
    seen, uniq = set(), []
    for r in out:
        if (r["sec"], r["ue"]) not in seen:
            seen.add((r["sec"], r["ue"]))
            uniq.append(r)
    return uniq, bad


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    if math.isinf(a) or math.isinf(b):
        return a == b
    return abs(a - b) <= 1e-3 + 1e-3 * abs(b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("shadow", nargs="?")
    ap.add_argument("--model", default=os.path.join(ML, "data", "model"))
    a = ap.parse_args()
    sh = a.shadow or os.path.join(ML, "data", "shadow", os.path.basename(a.run.rstrip("/")))
    p = os.path.join(sh, "replay.json")           # copied there by shadow.py when the run is a replay
    shift = json.load(open(p))["shift_s"] if os.path.exists(p) else 0
    live, bad_f = _rows(os.path.join(sh, "ml_features.csv"))
    pr, bad_p = _rows(os.path.join(sh, "ml_shadow.csv"))
    pred = {(r["sec"], r["ue"]): r for r in pr}
    if bad_f or bad_p:
        print(f"broken rows left out: {bad_f} in ml_features.csv, {bad_p} in ml_shadow.csv (two writers?)")
    fe, model = Features(Run(a.run)), Model(a.model)
    diff, n = {}, 0
    agree = pdiff = 0
    for r in live:
        pl = pred.get((r["sec"], r["ue"]))
        if pl is None:
            continue
        sec, ue = int(r["sec"]) - shift, int(r["ue"])
        off = fe.row(ue, sec)
        n += 1
        for k, v in off.items():
            if not same(num(r.get(k)), None if v is None else float(v)):
                diff[k] = diff.get(k, 0) + 1
        po = model.predict(ue, off)
        agree += int(po["alarm"]) == int(pl["alarm"])
        pdiff += abs(po["p_a"] - float(pl["p_a"]))
    late = sorted(float(p["late_ms"]) for p in pred.values())
    comp = sorted(float(p["compute_ms"]) for p in pred.values())
    print(f"{n} rows (seconds x UEs), shift {shift} s")
    print(f"forecast: alarm the same in {100 * agree / n:.1f} % of the rows, mean |p live - p offline| {pdiff / n:.3f}")
    print(f"time: late_ms median {late[len(late) // 2]:.1f}, max {late[-1]:.1f}; compute_ms median "
          f"{comp[len(comp) // 2]:.1f}, max {comp[-1]:.1f}")
    print("inputs that differ (share of rows):")
    for k, c in sorted(diff.items(), key=lambda kv: -kv[1]):
        print(f"  {k:<24} {100 * c / n:5.1f} %")
    if not diff:
        print("  none")


if __name__ == "__main__":
    main()
