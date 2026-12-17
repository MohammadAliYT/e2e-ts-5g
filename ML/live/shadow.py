#!/usr/bin/env python3
"""Shadow run of the ML model in the lab (phase 7 note, step 4). Needs ML/.venv (LightGBM). No sudo.

The model runs next to a normal run of Joint/exp/joint-run.sh. It reads the files of the run while the runner writes
them, and writes its forecast for each second and UE. It changes nothing: no file of the run, no controller, no lab.

  ML/.venv/bin/python ML/live/shadow.py --follow          wait for each new run folder in results/joint, one after the other
  ML/.venv/bin/python ML/live/shadow.py --run <run dir>   one run that is running now

Options: --model DIR (default ML/data/model, from ML/train/train.py --save), --out DIR (default ML/data/shadow).
Output per run, in <out>/<run name>/:
  ml_shadow.csv     sec, ue, p_a (target A: bad in the next 3 s), thr, alarm, cause (target B) and its 4 shares,
                    t_done (epoch s), late_ms (t_done - (sec + 0.3 s): > 0 = later than the decision of the controller),
                    compute_ms, n_missing (inputs without a value)
  ml_features.csv   sec, ue and all inputs (dataset/features.py), for ML/live/parity.py
  shadow.log        start, end, counts

Advice mode for the mode joint-ml of Joint/exp/joint-run.sh (the runner starts it):
  ML/.venv/bin/python ML/live/shadow.py --run <run dir> --advice --model DIR
  writes <run dir>/ml_advice.csv (sec, ue, alarm, cause, p_a, t_done) for the joint controller (Joint/ctrl/joint_rules/ml_advice.py),
  and the files above in <run dir>/ml/. Forecast at T + 0.2 s (ADVICE_OFFSET_S), so that it is ready before the decision at
  T + 0.3 s. A row that comes after the decision is not used (the controller checks t_done).

Timing as the joint controller (Joint/ctrl/joint_ctrl.py:93): the forecast of second T is made at T + 0.3 s. Between
two forecasts the files are read each 0.05 s, so that the read time of the irtt replies is close to their arrival.
End of a run: tend in settings.txt (the runner writes it last), or MAX_RUN_S after t0.
"""
import argparse
import csv
import fcntl
import json
import math
import os
import shutil
import sys
import time

ML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ML)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lightgbm as lgb                                 # noqa: E402
import numpy as np                                     # noqa: E402

from dataset.features import Features                  # noqa: E402
from live_run import LiveRun                           # noqa: E402

RUNS = os.path.join(ML, "..", "results", "joint")
DECIDE_OFFSET_S = 0.3
ADVICE_OFFSET_S = 0.2
ADVICE = ["sec", "ue", "alarm", "cause", "p_a", "t_done"]
POLL_S = 0.05
MAX_RUN_S = 900
WAIT_T0_S = 900


class Model:
    def __init__(self, path):
        with open(os.path.join(path, "meta.json")) as f:
            self.meta = json.load(f)
        self.feats = self.meta["features"]
        self.a = {int(u): (lgb.Booster(model_file=os.path.join(path, v["file"])), v["thr"]) for u, v in self.meta["a"].items()}
        self.b = lgb.Booster(model_file=os.path.join(path, self.meta["b"]["file"]))
        self.classes = self.meta["b"]["classes"]

    def vec(self, row):
        return np.array([[np.nan if row.get(k) is None else float(row[k]) for k in self.feats]], dtype=np.float32)

    def predict(self, ue, row):
        x = self.vec(row)
        bst, thr = self.a[ue]
        p = float(bst.predict(x, num_threads=1)[0])
        pb = self.b.predict(x, num_threads=1)[0]
        out = {"p_a": round(p, 4), "thr": round(thr, 4), "alarm": int(p >= thr),
               "cause": self.classes[int(np.argmax(pb))], "n_missing": int(np.isnan(x).sum())}
        for c, v in zip(self.classes, pb):
            out[f"p_{c}"] = round(float(v), 4)
        return out


def shadow_run(path, model, out_root, newer=lambda: False, advice=False):
    name = os.path.basename(path.rstrip("/"))
    out = os.path.join(path, "ml") if advice else os.path.join(out_root, name)
    offset = ADVICE_OFFSET_S if advice else DECIDE_OFFSET_S
    os.makedirs(out, exist_ok=True)
    log = open(os.path.join(out, "shadow.log"), "a")

    def say(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    run = LiveRun(path)
    start = time.time()
    while run.t0 is None:
        if time.time() - start > WAIT_T0_S or newer():
            say(f"{name}: no t0 (a newer run folder exists, or {WAIT_T0_S} s passed), skipped")
            return
        time.sleep(0.5)
        run.read_settings()
    run.mode, run.scenario = run.set.get("mode", ""), run.set.get("scenario", "")
    say(f"{name}: t0 {run.t0:.3f}, mode {run.mode}, timeline {run.scenario}")
    if os.path.exists(os.path.join(path, "replay.json")):          # a test with ML/live/replay_files.py
        shutil.copy(os.path.join(path, "replay.json"), out)
    f_ad = None
    if advice:
        f_ad = open(os.path.join(path, "ml_advice.csv"), "w", newline="")
        w_ad = csv.DictWriter(f_ad, ADVICE)
        w_ad.writeheader()
        f_ad.flush()
    f_sh = open(os.path.join(out, "ml_shadow.csv"), "w", newline="")
    f_fe = open(os.path.join(out, "ml_features.csv"), "w", newline="")
    w_sh = w_fe = None
    sec, n, alarms, late = math.ceil(run.t0) + 1, 0, 0, []
    while True:
        due = sec + offset
        while time.time() < due:
            run.refresh()
            time.sleep(min(POLL_S, max(0.0, due - time.time())))
        run.refresh()
        run.read_settings()
        if (run.tend is not None and sec > run.tend + 1) or sec > run.t0 + MAX_RUN_S:
            break
        c0 = time.time()
        run.prepare(c0)
        fe = Features(run)
        rows = []
        for ue in (1, 2):
            row = fe.row(ue, sec)
            pred = model.predict(ue, row)
            rows.append((ue, row, pred))
        done = time.time()
        if f_ad is not None:                # first: the controller waits for nothing, a late row is not used
            for ue, row, pred in rows:
                w_ad.writerow({"sec": sec, "ue": ue, "alarm": pred["alarm"], "cause": pred["cause"], "p_a": pred["p_a"],
                               "t_done": round(done, 3)})
            f_ad.flush()
        for ue, row, pred in rows:
            rec = dict({"sec": sec, "ue": ue}, **pred, t_done=round(done, 3), late_ms=round((done - due) * 1000, 1),
                       compute_ms=round((done - c0) * 1000, 1))
            if w_sh is None:
                w_sh = csv.DictWriter(f_sh, list(rec))
                w_sh.writeheader()
            w_sh.writerow(rec)
            fr = dict({"sec": sec, "ue": ue}, **{k: "" if v is None else v for k, v in row.items()})
            if w_fe is None:
                w_fe = csv.DictWriter(f_fe, list(fr))
                w_fe.writeheader()
            w_fe.writerow(fr)
            alarms += pred["alarm"]
        f_sh.flush()
        f_fe.flush()
        n += 1
        late.append((done - due) * 1000)
        sec += 1
    f_sh.close()
    f_fe.close()
    if f_ad is not None:
        f_ad.close()
    late.sort()
    say(f"{name}: end, {n} seconds, {alarms} alarms, late_ms median {late[len(late) // 2] if late else 0:.1f} "
        f"max {late[-1] if late else 0:.1f}")
    log.close()


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run")
    g.add_argument("--follow", action="store_true")
    ap.add_argument("--model", default=os.path.join(ML, "data", "model"))
    ap.add_argument("--out", default=os.path.join(ML, "data", "shadow"))
    ap.add_argument("--advice", action="store_true", help="with --run: write <run>/ml_advice.csv for joint-ml")
    a = ap.parse_args()
    if a.advice and not a.run:
        ap.error("--advice needs --run")
    if a.advice:
        a.out = os.path.join(a.run, "ml")
    os.makedirs(a.out, exist_ok=True)
    lock = open(os.path.join(a.out, "shadow.lock"), "a+")
    try:                            # one shadow at a time: two would write into the same files (15 Dec 14:10)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.seek(0)
        print(f"shadow: another shadow.py runs already (PID {lock.read().strip() or '?'}), stop", flush=True)
        return 1
    lock.seek(0)
    lock.truncate()
    lock.write(str(os.getpid()))
    lock.flush()
    os.nice(10)                     # the lab has priority (rt >= 0.98)
    model = Model(a.model)
    print(f"shadow: model {a.model} ({len(model.feats)} inputs), out {a.out}", flush=True)
    if a.run:
        shadow_run(a.run, model, a.out, advice=a.advice)
        return 0
    seen = set(os.listdir(RUNS))
    print(f"shadow: waiting for new run folders in {os.path.abspath(RUNS)}", flush=True)
    while True:
        new = sorted(d for d in set(os.listdir(RUNS)) - seen if os.path.isdir(os.path.join(RUNS, d)))
        for d in new:
            seen.add(d)
            shadow_run(os.path.join(RUNS, d), model, a.out,
                       lambda: any(x not in seen and os.path.isdir(os.path.join(RUNS, x)) for x in os.listdir(RUNS)))
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
