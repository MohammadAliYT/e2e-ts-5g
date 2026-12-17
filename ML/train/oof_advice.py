#!/usr/bin/env python3
"""Out-of-fold advice for the offline estimate of joint-ml (Joint/ctrl/test/replay_joint.py with REPLAY_ADVICE). Offline.

  ML/.venv/bin/python ML/train/oof_advice.py ML/data/table-0216.csv --drop s_on_du,ho_count --out ML/data/oof-advice [--only MODE]

Leave one timeline out, as train.py: for each timeline the models A (UE1, UE2) and B learn on all other timelines, with the
same rows, parameters and threshold rule as train.py (at most 1 false alarm per minute on the training timelines). Unlike
oof_a.csv of train.py, they forecast EVERY row of the left-out timeline (also the seconds in which the UE is bad), as the
advisor in the lab (ML/live/shadow.py --advice) does. Output: <out>/<run>/ml_advice.csv in the format of the advisor, with
t_done = sec + 0.2 (the advisor forecasts at T + 0.2 s). --only: write only the runs of this mode (the models use all rows)."""
import argparse
import csv
import os

import lightgbm as lgb
import numpy as np

from train import CAUSES, PARAMS, load, thr_for_fa


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("--out", required=True)
    ap.add_argument("--drop", default="")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    rows, feats, x = load(a.table, [d for d in a.drop.split(",") if d])
    scen = np.array([r["meta_scenario"] for r in rows])
    ue = np.array([int(r["ue"]) for r in rows])
    bad_now = np.array([r["y_bad_now"] == "1" for r in rows])
    onset = np.array([r["y_onset"] for r in rows])
    has_b = np.array([r["y_bad_now"] == "1" or r["y_bad_next"] == "1" for r in rows])
    y_b = np.array([CAUSES.index(r["y_cause"]) if h else -1 for r, h in zip(rows, has_b)])
    keep = np.array([not a.only or r["meta_mode"] == a.only for r in rows])
    groups = sorted({g for g, k in zip(scen, keep) if k})
    print(f"{len(rows)} rows, {len(feats)} inputs, {len(groups)} timelines with runs to write", flush=True)
    out = {}
    for n, g in enumerate(groups, 1):
        tr, te = scen != g, (scen == g) & keep
        res = {}
        for u in (1, 2):
            ia = tr & (ue == u) & ~bad_now & (onset != "")
            y = onset[ia].astype(int)
            m = lgb.LGBMClassifier(**PARAMS).fit(x[ia], y)
            thr = thr_for_fa(m.predict_proba(x[ia])[:, 1], y, ia.sum() / 60)
            it = np.where(te & (ue == u))[0]
            res[u] = (it, m.predict_proba(x[it])[:, 1], thr)
        ib = tr & has_b
        mb = lgb.LGBMClassifier(objective="multiclass", **PARAMS).fit(x[ib], y_b[ib])
        for u, (it, p, thr) in res.items():
            cause = np.array(mb.classes_)[mb.predict_proba(x[it]).argmax(1)]
            for i, pi, c in zip(it, p, cause):
                r = rows[i]
                out.setdefault(r["meta_run"], []).append(
                    {"sec": int(r["meta_sec"]), "ue": u, "alarm": int(pi >= thr), "cause": CAUSES[c], "p_a": round(float(pi), 4),
                     "t_done": round(int(r["meta_sec"]) + 0.2, 3)})
        print(f"{n}/{len(groups)} {g}: {te.sum()} rows", flush=True)
    for run, rs in out.items():
        os.makedirs(os.path.join(a.out, run), exist_ok=True)
        rs.sort(key=lambda r: (r["sec"], r["ue"]))
        with open(os.path.join(a.out, run, "ml_advice.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, ["sec", "ue", "alarm", "cause", "p_a", "t_done"])
            w.writeheader()
            w.writerows(rs)
    print(f"done: {len(out)} runs in {a.out}", flush=True)


if __name__ == "__main__":
    main()
