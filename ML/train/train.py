#!/usr/bin/env python3
"""First models on the training table (ML/dataset/build.py). Offline. Needs the virtual environment ML/.venv.

  ML/.venv/bin/python ML/train/train.py ML/data/table.csv [--out DIR] [--drop s_on_du,ho_count] [--save DIR]

Split: leave one timeline out. Each timeline (meta_scenario) is the test set once, the model learns on all other
timelines. Thus a score shows how the model works on a timeline that it did not see (phase 7 note, section 6.3).

Target A (early warning), one model per UE: rows in which the UE is good now (y_bad_now = 0). Answer: y_onset (the UE
is bad in one of the next 3 s). Scores: average precision (area under the precision-recall curve), and at the threshold
with at most 1 false alarm per minute of this UE on the training timelines: recall, precision, false alarms per minute.
Baseline: one value that the rules already see: UE2 the share of its packets within 10 ms in the last second
(rob_ul_in10, low = warning), UE1 its loss behind the PSA (flow_loss_behind_psa). A useful model must be
better than this baseline: the rules already see this value.

Out-of-fold result of target A, for each row: <out>/oof_a.csv (run, mode, sec, ue, p, thr, alarm). Each value comes
from the model that did not see the timeline of the row. base_alarm: the same for the baseline value. ML/train/vs_rules.py compares it with the moves of the rules.

Target B (cause), one model for both UEs: rows with a problem now or in the next 3 s. Answer: y_cause. Scores: F1 per
class, macro F1, confusion table.
"""
import argparse
import csv
import json
import os

import lightgbm as lgb
import numpy as np
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score

PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=50, subsample=0.8,
              subsample_freq=1, colsample_bytree=0.8, random_state=1, verbose=-1)
CAUSES = ["none", "radio", "core", "both"]


def load(path, drop=()):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    feats = [k for k in rows[0] if not k.startswith(("meta_", "y_")) and k not in drop]
    x = np.array([[float(r[k]) if r[k] != "" else np.nan for k in feats] for r in rows], dtype=np.float32)
    return rows, feats, x


def thr_for_fa(p, y, minutes, fa_per_min=1.0):
    """Lowest threshold with at most fa_per_min false alarms per minute (on training data)."""
    neg = np.sort(p[y == 0])[::-1]
    k = int(fa_per_min * minutes)
    return neg[k] + 1e-9 if k < len(neg) else 0.0


def target_a(rows, feats, x, ue, log, oof):
    idx = np.array([i for i, r in enumerate(rows) if r["ue"] == str(ue) and r["y_bad_now"] == "0" and r["y_onset"] != ""])
    y = np.array([int(rows[i]["y_onset"]) for i in idx])
    grp = np.array([rows[i]["meta_scenario"] for i in idx])
    # baseline: one value that the rules already see. UE2: share in the deadline (low = bad). UE1: loss behind its PSA
    base = -x[idx, feats.index("rob_ul_in10")] if ue == 2 else x[idx, feats.index("flow_loss_behind_psa")]
    base = np.nan_to_num(base, nan=float(np.nanmin(base)))
    p = np.zeros(len(idx))
    alarm = np.zeros(len(idx), dtype=bool)
    imp = np.zeros(len(feats))
    per = []
    for g in sorted(set(grp)):
        te, tr = grp == g, grp != g
        m = lgb.LGBMClassifier(**PARAMS).fit(x[idx[tr]], y[tr])
        p_tr = m.predict_proba(x[idx[tr]])[:, 1]
        thr = thr_for_fa(p_tr, y[tr], tr.sum() / 60)
        p[te] = m.predict_proba(x[idx[te]])[:, 1]
        alarm[te] = p[te] >= thr
        # the baseline with the same rule for its threshold (at most 1 false alarm per minute on the training timelines)
        b_alarm = base[te] >= thr_for_fa(base[tr], y[tr], tr.sum() / 60)
        for i, pi, al, bal in zip(idx[te], p[te], alarm[te], b_alarm):
            oof.append({"run": rows[i]["meta_run"], "mode": rows[i]["meta_mode"], "sec": rows[i]["meta_sec"], "ue": ue,
                        "p": round(float(pi), 4), "thr": round(float(thr), 4), "alarm": int(al), "base_alarm": int(bal)})
        imp += m.booster_.feature_importance("gain")
        if y[te].sum():
            per.append((g, int(y[te].sum()), int((alarm[te] & (y[te] == 1)).sum()), int((alarm[te] & (y[te] == 0)).sum()),
                        round(te.sum() / 60, 1)))
    minutes = len(idx) / 60
    out = {"ue": ue, "rows": int(len(idx)), "onsets": int(y.sum()),
           "ap_model": round(float(average_precision_score(y, p)), 3),
           "ap_baseline": round(float(average_precision_score(y, base)), 3),
           "ap_random": round(float(y.mean()), 3),
           "recall_at_1fa_min": round(float((alarm & (y == 1)).sum() / y.sum()), 3),
           "precision_at_1fa_min": round(float((alarm & (y == 1)).sum() / max(1, alarm.sum())), 3),
           "false_alarms_per_min": round(float((alarm & (y == 0)).sum() / minutes), 2),
           "top_features": [feats[i] for i in np.argsort(imp)[::-1][:12]],
           "per_timeline": [dict(zip(("timeline", "onsets", "found", "false_alarms", "minutes"), v)) for v in per]}
    log.append(out)
    return out


def target_b(rows, feats, x, log):
    idx = np.array([i for i, r in enumerate(rows) if r["y_bad_now"] == "1" or r["y_bad_next"] == "1"])
    y = np.array([CAUSES.index(rows[i]["y_cause"]) for i in idx])
    grp = np.array([rows[i]["meta_scenario"] for i in idx])
    pred = np.zeros(len(idx), dtype=int)
    imp = np.zeros(len(feats))
    for g in sorted(set(grp)):
        te, tr = grp == g, grp != g
        m = lgb.LGBMClassifier(objective="multiclass", **PARAMS).fit(x[idx[tr]], y[tr])
        pr = m.predict_proba(x[idx[te]])
        pred[te] = np.array(m.classes_)[pr.argmax(1)]
        imp += m.booster_.feature_importance("gain")
    out = {"rows": int(len(idx)), "count": {c: int((y == k).sum()) for k, c in enumerate(CAUSES)},
           "f1": {c: round(float(v), 3) for c, v in zip(CAUSES, f1_score(y, pred, labels=range(4), average=None))},
           "macro_f1": round(float(f1_score(y, pred, labels=range(4), average="macro")), 3),
           "confusion_rows_true_cols_pred": confusion_matrix(y, pred, labels=range(4)).tolist(),
           "top_features": [feats[i] for i in np.argsort(imp)[::-1][:12]]}
    log.append(out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "scores"))
    ap.add_argument("--save", default="", help="folder: also train the final models on all timelines and save them")
    ap.add_argument("--drop", default="", help="inputs to leave out, comma-separated (for example s_on_du,ho_count)")
    a = ap.parse_args()
    rows, feats, x = load(a.table, [d for d in a.drop.split(",") if d])
    print("left out:", a.drop or "-")
    print(f"{len(rows)} rows, {len(feats)} inputs, {len({r['meta_scenario'] for r in rows})} timelines")
    log, oof = [], []
    for ue in (2, 1):
        r = target_a(rows, feats, x, ue, log, oof)
        print(f"\nA UE{ue}: {r['rows']} rows, {r['onsets']} onsets | AP model {r['ap_model']}, baseline "
              f"{r['ap_baseline']}, random {r['ap_random']} | at <= 1 false alarm/min (train): recall "
              f"{r['recall_at_1fa_min']}, precision {r['precision_at_1fa_min']}, false alarms/min "
              f"{r['false_alarms_per_min']}")
        print("   top:", ", ".join(r["top_features"]))
        for v in r["per_timeline"]:
            print(f"   {v['timeline']:<24} onsets {v['onsets']:>4} found {v['found']:>4} false {v['false_alarms']:>4} "
                  f"({v['minutes']} min)")
    r = target_b(rows, feats, x, log)
    print(f"\nB cause: {r['rows']} rows {r['count']} | F1 {r['f1']} | macro {r['macro_f1']}")
    print("   confusion (rows true, cols predicted none radio core both):", r["confusion_rows_true_cols_pred"])
    print("   top:", ", ".join(r["top_features"]))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "scores.json"), "w") as f:
        json.dump(log, f, indent=1)
    with open(os.path.join(a.out, "oof_a.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, list(oof[0]))
        w.writeheader()
        w.writerows(oof)
    if a.save:
        save(rows, feats, x, a.save, a.table)


def save(rows, feats, x, out, table):
    """Final models on all timelines, for ML/live/shadow.py. LightGBM text format, and meta.json with the inputs in
    their order, the threshold of each target A model (at most 1 false alarm per minute on all rows) and the classes."""
    os.makedirs(out, exist_ok=True)
    meta = {"features": feats, "table": os.path.abspath(table), "rows": len(rows), "params": PARAMS, "a": {}, "causes": CAUSES}
    for ue in (2, 1):
        idx = np.array([i for i, r in enumerate(rows) if r["ue"] == str(ue) and r["y_bad_now"] == "0" and r["y_onset"] != ""])
        y = np.array([int(rows[i]["y_onset"]) for i in idx])
        m = lgb.LGBMClassifier(**PARAMS).fit(x[idx], y)
        thr = thr_for_fa(m.predict_proba(x[idx])[:, 1], y, len(idx) / 60)
        m.booster_.save_model(os.path.join(out, f"a_ue{ue}.txt"))
        meta["a"][str(ue)] = {"file": f"a_ue{ue}.txt", "thr": float(thr), "rows": int(len(idx)), "onsets": int(y.sum())}
    idx = np.array([i for i, r in enumerate(rows) if r["y_bad_now"] == "1" or r["y_bad_next"] == "1"])
    y = np.array([CAUSES.index(rows[i]["y_cause"]) for i in idx])
    m = lgb.LGBMClassifier(objective="multiclass", **PARAMS).fit(x[idx], y)
    m.booster_.save_model(os.path.join(out, "b_cause.txt"))
    meta["b"] = {"file": "b_cause.txt", "rows": int(len(idx)), "classes": [CAUSES[c] for c in m.classes_]}
    with open(os.path.join(out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print(f"models saved: {out}")


if __name__ == "__main__":
    main()
