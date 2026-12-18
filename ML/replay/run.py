#!/usr/bin/env python3
"""Step 2 of the offline replay with and without the ML advice: the replays. Offline, Python 3 standard library only.

  python3 ML/replay/run.py [--dir ML/data/replay-advice] [--jobs 12]

Starts Joint/ctrl/test/replay_joint.py (REPLAY_NOISE=recorded) with the controller code of Joint/ctrl for each run of
<dir>/adv/live and each version: off (E2E_ML_ADVICE=off), live, heldout, perfect (advice.py), and for the joint-ml runs
recorded (the advice of the lab, ml_advice.csv of the run). Output: <dir>/out/<version>/<run>/decisions.csv, ran_decide.csv,
ctrl-ti.log, ho-cmd.txt. The copies of the input files are deleted (1 GB for 180 runs). Do not use it during a lab batch."""
import argparse
import os
import subprocess
import sys
from multiprocessing.pool import ThreadPool

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REPLAY = os.path.join(ROOT, "Joint", "ctrl", "test", "replay_joint.py")
RUNS = os.path.join(ROOT, "results", "joint")
COPIES = ("robot-live.txt", "probe-live.txt", "counters.csv", "echo.csv", "ran.csv", "ran_state.csv", "ml_advice.csv")


def replay(job):
    run, out, advice = job
    env = {k: v for k, v in os.environ.items() if not k.startswith(("REPLAY_", "E2E_"))}
    env.update(REPLAY_NOISE="recorded", REPLAY_SET=f"E2E_ML_ADVICE={'on' if advice else 'off'}")
    if advice:
        env["REPLAY_ADVICE"] = advice
    p = subprocess.run([sys.executable, "-I", "-B", REPLAY, os.path.join(ROOT, "Joint", "ctrl"), os.path.join(RUNS, run), out],
                       env=env, capture_output=True, text=True)
    for n in COPIES:
        if os.path.exists(os.path.join(out, n)):
            os.remove(os.path.join(out, n))
    return None if p.returncode == 0 and "exit code 0" in p.stdout else f"{out}: {(p.stdout + p.stderr)[-300:]}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "ML", "data", "replay-advice"))
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    d, jobs = os.path.abspath(a.dir), []
    for run in sorted(os.listdir(os.path.join(d, "adv", "live"))):
        jobs.append((run, os.path.join(d, "out", "off", run), None))
        for v in ("live", "heldout", "perfect"):
            jobs.append((run, os.path.join(d, "out", v, run), os.path.join(d, "adv", v, run, "ml_advice.csv")))
        if "-joint-ml-" in run:
            jobs.append((run, os.path.join(d, "out", "recorded", run), os.path.join(RUNS, run, "ml_advice.csv")))
    with ThreadPool(a.jobs) as p:
        bad = [x for x in p.map(replay, jobs) if x]
    print(f"{len(jobs)} replays, {len(bad)} failed", *bad[:5], sep="\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
