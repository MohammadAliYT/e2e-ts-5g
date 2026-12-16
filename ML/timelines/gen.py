#!/usr/bin/env python3
"""Writes random joint timelines for the ML runs (notes/phase7-ml-controller.md section 5).

Usage: python3 ML/timelines/gen.py [--n 30] [--test 6] [--seed 1215] [--out ML/timelines]
Output in --out:
  ml-rNN.txt   one timeline each, format of Joint/exp/timeline.py (each file is checked with it)
  index.csv    one row per episode: timeline, type, start s, end s, values
  split.json   seed, the timelines for training and the held-out timelines for the test
The same seed gives the same files.

Each timeline has 1 to 3 episodes. An episode is one problem with its start and, in most types, its recovery:
  walk    a UE walks to the other DU (steps as t1-walk and joint-story), sometimes back
  jump    a UE is near the other DU at once (as t8-core-in-handover), sometimes back
  noise   noise at a DU goes up 1 dB per 1 or 2 s (as t2-uplink-breaks), then goes away at once
  n9      N9 of PSA-A or PSA-B 5 or 10 ms slower (as t3-psa-slow, Core/exp/scenarios/c1-mild.txt)
  cut     N9 of PSA-B cut (as psa-b-dead)
  rate    PSA-A passes only 1 or 2 Mbit/s (as t4-psa-full; 2 Mbit/s is not full with the default load)
  fault   100 % loss on PSA-A (as Core/exp/scenarios/e-fault-ue1.txt)
  load    second upload of UE1, 4 or 8 Mbit/s (as Core/exp/scenarios/c2-mixed.txt)
Episodes can overlap in time. Limits (evidence in the README of this folder):
  - no step before 20 s (CAL_S of timeline.py), the last step at least 10 s before the end
  - one episode at a time for each UE, DU, PSA and for the upload of UE1
  - one walk or jump for each UE in a timeline: each move starts from the start DU of the UE
  - one rate or fault episode on PSA-A in a timeline (same qdisc; timeline.py refuses rate and fault together)
  - no fault and no rate step on PSA-B (the runner limits PSA-B to 6 Mbit/s, RATE_B_MBIT)
  - path loss at most 15 dB (t1-walk) and no link loss and restore (c3-link-lost: rt 0.90 at the restore)
  - noise at a DU only while each UE link to that DU is at most 6 dB, or at its start value on a DU that the UE did not
    start on, and no path loss step on a link to that DU during the noise (t2-uplink-breaks: a lost link, then rt 0.90
    when the noise goes away)
  - highest noise + path loss of each such link <= -48 (NOISE_LOSS_MAX): the uplink SNR falls 1 dB for each dB of
    noise and of path loss (tools/rfsim-hub/rfsim-hub.cpp: gain_lin, noise added after the sum). t2-uplink-breaks:
    -48 dBFS at 0 dB, UL SNR 6.6 dB, the link holds. ml-r11 (15 Dec): UE2 at 5 dB, -50 dBFS, UL SNR 5.2 dB, the link
    stops; rt 0.90 and 0.91 in joint-new. Fixed timeline: ml-r11b
"""
import argparse
import csv
import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "Joint/exp/timeline.py"
CAL_S = 20
LAST_GAP_S = 10
MAX_LOSS_DB = 15
NOISE_OK_DB = 6
NOISE_LOSS_MAX = -48     # highest noise dBFS + path loss dB on a link that can serve the UE
HOME = {"ue1": "du1", "ue2": "du2"}          # start DU of each UE (INIT_DEFAULT of timeline.py)
OTHER = {"du1": "du2", "du2": "du1"}
TYPES = {"walk": 2, "jump": 1, "noise": 2, "n9": 2, "cut": 1, "rate": 1.5, "fault": 1, "load": 1}
RADIO = {"walk", "jump", "noise"}


class Episode:
    def __init__(self, kind, res, steps, text):
        self.kind, self.res, self.steps, self.text = kind, res, steps, text   # steps: [(relative s, step)]

    def shifted(self, t0):
        return [(t0 + t, s) for t, s in self.steps]


def walk(rng, init):
    ue = rng.choice(["ue1", "ue2"])
    src, dst = HOME[ue], OTHER[HOME[ue]]
    dt = rng.choice([3, 4, 5])
    final = rng.choice([6, 8, 10, 12, 15])
    near = [x for x in (6, 3, 0) if x < init[(ue, dst)]]
    away = [x for x in range(2, final, 2)] + [final]
    way = [f"loss {ue} {dst} {x}" for x in near] + [f"loss {ue} {src} {x}" for x in away]
    steps = [(i * dt, s) for i, s in enumerate(way)]
    back = rng.random() < 0.6
    if back:
        t = steps[-1][0] + rng.randint(15, 40)
        home = [x for x in reversed([0] + away[:-1])]
        ret = [f"loss {ue} {src} {x}" for x in home] + [f"loss {ue} {dst} {x}" for x in reversed(near[:-1])] \
            + [f"loss {ue} {dst} {init[(ue, dst)]:g}"]
        steps += [(t + i * dt, s) for i, s in enumerate(ret)]
    return Episode("walk", {ue, "once-" + ue}, steps, f"{ue} {src}->{dst} step {dt}s to {final}dB" + (" and back" if back else ""))


def jump(rng, init):
    ue = rng.choice(["ue1", "ue2"])
    src, dst = HOME[ue], OTHER[HOME[ue]]
    steps = [(0, f"loss {ue} {dst} 0"), (0, f"loss {ue} {src} 5")]
    back = rng.random() < 0.6
    if back:
        t = rng.randint(20, 50)
        steps += [(t, f"loss {ue} {src} 0"), (t, f"loss {ue} {dst} {init[(ue, dst)]:g}")]
    return Episode("jump", {ue, "once-" + ue}, steps, f"{ue} {src}->{dst}" + (" and back" if back else ""))


def noise(rng, init):
    du = rng.choice(["du1", "du2"])
    lo, hi, dt = rng.choice([-58, -57, -56]), rng.choice([-52, -50, -48]), rng.choice([1, 2])
    steps = [(i * dt, f"noise {du} {lv}") for i, lv in enumerate(range(lo, hi + 1))]
    steps.append((steps[-1][0] + rng.randint(15, 45), f"noise {du} -75"))
    ep = Episode("noise", {du}, steps, f"{du} {lo} to {hi} dBFS, 1 dB per {dt}s")
    ep.hi = hi
    return ep


def n9(rng, init):
    psa, ms = rng.choice(["a", "a", "b"]), rng.choice([5, 10])
    return Episode("n9", {"n9" + psa}, [(0, f"n9 {psa} {ms}"), (rng.randint(20, 50), f"n9 {psa} 0")], f"PSA-{psa.upper()} +{ms} ms")


def cut(rng, init):
    return Episode("cut", {"n9b"}, [(0, "n9 b cut"), (rng.randint(15, 40), "n9 b 0")], "PSA-B N9 cut")


def rate(rng, init):
    mb = rng.choice([1, 2])
    return Episode("rate", {"qa", "once-qa", "rate-a"}, [(0, f"rate a {mb}"), (rng.randint(20, 50), "rate a off")], f"PSA-A {mb} Mbit/s")


def fault(rng, init):
    return Episode("fault", {"qa", "once-qa", "fault-a"}, [(0, "fault a on"), (rng.randint(10, 30), "fault a off")], "PSA-A 100 % loss")


def load(rng, init):
    mb = rng.choice([4, 8])
    return Episode("load", {"cam"}, [(0, f"cam-load {mb}"), (rng.randint(20, 50), "cam-load off")], f"UE1 +{mb} Mbit/s")


MAKE = {"walk": walk, "jump": jump, "noise": noise, "n9": n9, "cut": cut, "rate": rate, "fault": fault, "load": load}


def loss_at(init, steps, ue, du, t):
    """Path loss of the link ue-du at time t (the last loss step at or before t, else the start value)."""
    v = init.get((ue, du), 0.0)
    for s_t, s in steps:
        w = s.split()
        if s_t <= t and w[0] == "loss" and w[1] == ue and w[2] == du:
            v = float(w[3])
    return v


def noise_ok(init, placed):
    """The noise limit of the module text, checked each second of each noise episode."""
    steps = sorted(s for _, ep_steps in placed for s in ep_steps)
    for ep, ep_steps in placed:
        if ep.kind != "noise":
            continue
        du = next(iter(ep.res))
        a, b = ep_steps[0][0], ep_steps[-1][0]
        if any(a <= t <= b and s.split()[0] == "loss" and s.split()[2] == du for t, s in steps):
            return False
        for ue in ("ue1", "ue2"):
            for t in range(int(a), int(b) + 1):
                v = loss_at(init, steps, ue, du, t)
                serve = v <= min(NOISE_OK_DB, NOISE_LOSS_MAX - ep.hi)
                if not (serve or (v == init.get((ue, du), 0.0) and HOME[ue] != du and v > NOISE_OK_DB)):
                    return False
    return True


def one(rng):
    """One timeline: (init dict, end s, [(episode, absolute steps)]). Tries until all limits hold."""
    for _ in range(10000):
        init = {("ue1", "du2"): 10.0, ("ue2", "du1"): float(rng.choice([5, 10]))}
        end = rng.randint(150, 185)
        n = rng.choices([1, 2, 3], weights=[2, 5, 3])[0]
        kinds = rng.choices(list(TYPES), weights=list(TYPES.values()), k=n)
        placed, used, ok = [], [], True
        for k in kinds:
            ep = MAKE[k](rng, init)
            span = ep.steps[-1][0]
            if end - LAST_GAP_S - span < CAL_S + 2:
                ok = False
                break
            t0 = rng.randint(CAL_S + 2, int(end - LAST_GAP_S - span))
            win = (t0, t0 + span + (5 if k in RADIO else 3))   # a short gap after the recovery of the same thing
            for (r, w) in used:
                if r & ep.res and not (win[1] < w[0] or w[1] < win[0]):
                    ok = False
            if any(x.startswith("once-") and x in r for x in ep.res for r, _ in used):
                ok = False   # one move per UE (it starts from its start DU), and rate or fault on PSA-A, per timeline
            if not ok:
                break
            used.append((ep.res, win))
            placed.append((ep, ep.shifted(t0)))
        if ok and all(abs(float(s.split()[-1])) <= MAX_LOSS_DB for _, st in placed for _, s in st if s.startswith("loss")) \
                and noise_ok(init, placed):
            return init, end, placed
    raise RuntimeError("no timeline within the limits after 10000 tries")


def write(path, name, seed, init, end, placed):
    lines = [f"# {name}: random timeline for the ML runs (ML/timelines/gen.py, seed {seed}). Not one of the tests 1 to 10.",
             "# Episodes (start s, type, values):"]
    for ep, st in sorted(placed, key=lambda p: p[1][0][0]):
        lines.append(f"#   {st[0][0]:>3g} s  {ep.kind:<5}  {ep.text}")
    lines += ["# There is no expected move: the runs give data for the model (notes/phase7-ml-controller.md section 5)."]
    lines += [f"init loss {ue} {du} {v:g}" for (ue, du), v in sorted(init.items())]
    for t, s in sorted((t, s) for _, st in placed for t, s in st):
        lines.append(f"{t:g} {s}")
    lines.append(f"{end} end")
    path.write_text("\n".join(lines) + "\n")


def split(rng, names, kinds, n_test):
    """Held-out timelines: each type must be in the test part and in the training part."""
    for _ in range(10000):
        test = sorted(rng.sample(names, n_test))
        tk = set().union(*(kinds[x] for x in test))
        rk = set().union(*(kinds[x] for x in names if x not in test))
        if tk == rk == set(TYPES):
            return test
    raise RuntimeError("no split with all types in both parts")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--test", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1215)
    ap.add_argument("--out", default=str(ROOT / "ML/timelines"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    names, kinds, rows = [], {}, []
    for i in range(1, a.n + 1):
        name = f"ml-r{i:02d}"
        init, end, placed = one(rng)
        f = out / f"{name}.txt"
        write(f, name, a.seed, init, end, placed)
        r = subprocess.run([sys.executable, "-I", "-B", str(CHECK), str(f), "6"], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"timeline.py refuses {f}: {r.stderr.strip()}")
        names.append(name)
        kinds[name] = {ep.kind for ep, _ in placed}
        for ep, st in placed:
            rows.append([name, ep.kind, st[0][0], st[-1][0], ep.text])
    test = split(rng, names, kinds, a.test)
    with open(out / "index.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["timeline", "type", "start_s", "end_s", "values"])
        w.writerows(rows)
    (out / "split.json").write_text(json.dumps(
        {"seed": a.seed, "train": [x for x in names if x not in test], "test": test}, indent=1) + "\n")
    count = {k: sum(1 for r in rows if r[1] == k) for k in TYPES}
    print(f"{len(names)} timelines in {out}, {len(rows)} episodes: " + ", ".join(f"{k} {v}" for k, v in count.items()))
    print("held out: " + " ".join(test))


if __name__ == "__main__":
    main()
