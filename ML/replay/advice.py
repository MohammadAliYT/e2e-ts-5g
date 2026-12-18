#!/usr/bin/env python3
"""Step 1 of the offline replay with and without the ML advice (phase 7 note, section 11.3): the advice files. Offline.

  ML/.venv/bin/python ML/replay/advice.py [--until 2026-12-18T10:00] [--table ML/data/table-0216.csv] [--model ML/data/model-0216]

Runs: the valid runs of results/joint/summary.csv in the modes joint-new(-a2) and joint-ml(-a2) with late_snr_fast=on (a2) in
controller-settings.txt, up to --until. The training table must not hold one of these runs (checked).
Output in <out> (default ML/data/replay-advice):
  table.csv                        inputs and answers of each second of these runs (dataset/build.py)
  adv/<version>/<run>/ml_advice.csv   advice in the format of the advisor (live/shadow.py --advice), t_done = sec + 0.2
Versions:
  live      the model of the lab (--model)
  heldout   for each timeline, models that learn on all other timelines of the training table (parameters and threshold as train.py)
  perfect   no model: a warning if the UE is bad now or in the next 3 s, with the injected cause (the answers of the table)
Limit of perfect: the answers come from the recording, so they also hold the bad seconds of the recorded moves."""
import argparse
import csv
import json
import multiprocessing
import os
import sys

ML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ML, os.path.join(ML, "train")]
import lightgbm as lgb                                               # noqa: E402
import numpy as np                                                   # noqa: E402

from dataset.build import rows_of                                    # noqa: E402
from train import CAUSES, PARAMS, load, thr_for_fa                   # noqa: E402

RUNS = os.path.join(ML, "..", "results", "joint")
MODES = ("joint-new", "joint-new-a2", "joint-ml", "joint-ml-a2")
DROP = ["s_on_du", "ho_count"]


def select(until):
    out = []
    with open(os.path.join(RUNS, "summary.csv")) as f:
        for r in csv.DictReader(f):
            if r["valid"] != "yes" or r["mode"] not in MODES or r["time"] > until:
                continue
            p = os.path.join(RUNS, r["dir"], "controller-settings.txt")
            if os.path.exists(p) and "late_snr_fast=on" in open(p).read():
                out.append(r["dir"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="9999")
    ap.add_argument("--table", default=os.path.join(ML, "data", "table-0216.csv"))
    ap.add_argument("--model", default=os.path.join(ML, "data", "model-0216"))
    ap.add_argument("--out", default=os.path.join(ML, "data", "replay-advice"))
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    names = select(a.until)
    with multiprocessing.Pool(a.jobs) as p:
        rows = [r for part in p.map(rows_of, [os.path.join(RUNS, n) for n in names]) for r in part]
    os.makedirs(a.out, exist_ok=True)
    table = os.path.join(a.out, "table.csv")
    with open(table, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: "" if v is None else v for k, v in r.items()})

    tr, feats, x = load(a.table, DROP)
    te, feats_te, xt = load(table, DROP)
    with open(os.path.join(a.model, "meta.json")) as f:
        meta = json.load(f)
    if not feats == feats_te == meta["features"]:
        sys.exit("the inputs of the table, the runs and the model are not the same")
    both = {r["meta_run"] for r in tr} & {r["meta_run"] for r in te}
    if both:
        sys.exit(f"{len(both)} of the runs are in the training table, for example {min(both)}")
    print(f"{len(names)} runs, {len(te)} rows, {len(feats)} inputs, no run in the training table", flush=True)

    scen, ue = np.array([r["meta_scenario"] for r in tr]), np.array([int(r["ue"]) for r in tr])
    bad_now, onset = np.array([r["y_bad_now"] == "1" for r in tr]), np.array([r["y_onset"] for r in tr])
    has_b = np.array([r["y_bad_now"] == "1" or r["y_bad_next"] == "1" for r in tr])
    y_b = np.array([CAUSES.index(r["y_cause"]) if h else -1 for r, h in zip(tr, has_b)])
    t_scen, t_ue = np.array([r["meta_scenario"] for r in te]), np.array([int(r["ue"]) for r in te])
    out = {"live": {}, "heldout": {}, "perfect": {}}

    def put(version, idx, p, thr, causes):
        for i, pi, c in zip(idx, p, causes):
            r = te[i]
            out[version].setdefault(r["meta_run"], []).append(
                (int(r["meta_sec"]), int(r["ue"]), int(pi >= thr), c, round(float(pi), 4)))

    b = lgb.Booster(model_file=os.path.join(a.model, meta["b"]["file"]))
    for u in (1, 2):
        i, m = np.where(t_ue == u)[0], meta["a"][str(u)]
        p = lgb.Booster(model_file=os.path.join(a.model, m["file"])).predict(xt[i])
        put("live", i, p, m["thr"], [meta["b"]["classes"][k] for k in b.predict(xt[i]).argmax(1)])
    for g in sorted(set(t_scen)):
        t = scen != g
        ib = t & has_b
        mb = lgb.LGBMClassifier(objective="multiclass", **PARAMS).fit(x[ib], y_b[ib])
        for u in (1, 2):
            ia = t & (ue == u) & ~bad_now & (onset != "")
            y = onset[ia].astype(int)
            m = lgb.LGBMClassifier(**PARAMS).fit(x[ia], y)
            thr = thr_for_fa(m.predict_proba(x[ia])[:, 1], y, ia.sum() / 60)
            i = np.where((t_scen == g) & (t_ue == u))[0]
            cause = np.array(mb.classes_)[mb.predict_proba(xt[i]).argmax(1)]
            put("heldout", i, m.predict_proba(xt[i])[:, 1], thr, [CAUSES[k] for k in cause])
        print(f"held out: {g}", flush=True)
    for r in te:
        w = int(r["y_bad_now"] == "1" or r["y_bad_next"] == "1")
        out["perfect"].setdefault(r["meta_run"], []).append((int(r["meta_sec"]), int(r["ue"]), w, r["y_cause"], w))
    for version, runs in out.items():
        for name, rs in runs.items():
            d = os.path.join(a.out, "adv", version, name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "ml_advice.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["sec", "ue", "alarm", "cause", "p_a", "t_done"])
                for v in sorted(rs):
                    w.writerow([*v, round(v[0] + 0.2, 3)])
    print(f"done: {a.out}", flush=True)


if __name__ == "__main__":
    main()
