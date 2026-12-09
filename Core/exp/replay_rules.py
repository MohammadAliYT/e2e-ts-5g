#!/usr/bin/env python3
"""Offline replay of the robot rules C1 and C4 of the core controller on the irtt JSON of core-run.sh runs
(phase 5, Stage 5; notes/phase5-stage5-core-ctrl.md sections 7 and 8). No lab needed.

Rules (Core/ctrl/decide/rules.py):
  C1 old  : worst share within 10 ms < 50 % (1 s window); 3 flagged windows in a row = MOVE
  C1 new3 : old, or DL minimum (1 s) > reference + 1 ms, or UL minimum (3 s) > reference + 3 ms
  C1 new5 : as new3 with a 5 s UL window (decided by Ali on 8 Dec)
  C4 old  : probe worst share >= 70 % over 5 s for 10 s = RETURN
  C4 new  : probe DL minimum <= reference + 1 ms and UL minimum <= reference + 3 ms over 5 s for 10 s
Reference: fastest UL and DL one-way delay of the first 20 s (robot and probe separately).
Truth: the slow and fault phases of the timeline (TRUTH); the robot exit per second comes from counters.csv.
A window is judged if it ends between 6 s and the timeline end; windows from 1 s before to 7 s after a phase change
or a move, and fault phases up to 7 s after their end, are not judged. Detection = first 3 flagged windows in a
row within 20 s after the start of a slow phase, robot on PSA-A. A run marked "T" was used to tune the values.
Output per run: judged windows, flagged good windows (fg), false moves, detection time; C4: RETURN time after the
end of the slow phase and false RETURNs.
Usage (from results/core-exp): LC_ALL=C python3 -I ../../Core/exp/replay_rules.py [--ul-shift <ms>] <run dir>...
  --ul-shift <ms>: adds <ms> to the UL one-way delay in 20 s .. 70 s (synthetic UL-only delay; use runs on a good
  path, for example static) and judges this phase as slow.
"""
import json, os, sys

TRUTH = {  # timeline -> (slow A intervals, B fault intervals)
    "c1-delay": ([(20, 70)], []), "c1-mild": ([(20, 70)], []), "c3-fault": ([(20, 110)], [(50, 70)]),
    "c-alt": ([(20, 60)], [(65, 85)])}
TL_END = {"c1-delay": 120, "c1-mild": 120, "c3-fault": 140, "c-alt": 120}   # timeline "end" step; later seconds are teardown
SETTLE = 2.0   # s after a phase change or a move that are not judged


def load(path, t0):
    rt = json.load(open(path))["round_trips"]
    out = []
    for r in rt:
        t = r["timestamps"]["client"]["send"]["wall"] / 1e9 - t0
        ok = r["lost"] == "false"
        out.append((t, ok, r["delay"].get("send", 0) / 1e6 if ok else None, r["delay"].get("receive", 0) / 1e6 if ok else None))
    return out


def exits(run, t0):
    """robot exit per second from counters.csv: dict second -> 'a' | 'b' | ''"""
    rows = [l.split() for l in open(f"{run}/counters.csv")]
    h = rows[0]; ia, ib = h.index("rob_ul_a"), h.index("rob_ul_b")
    ex = {}
    prev = None
    for r in rows[1:]:
        try:
            t = float(r[0]) - t0; a, b = float(r[ia]), float(r[ib])
        except (ValueError, IndexError):
            continue
        if prev:
            da, db = a - prev[1], b - prev[2]
            ex[int(t)] = "a" if da > 0.8 * (da + db) and da + db > 0 else ("b" if db > 0.8 * (da + db) and da + db > 0 else "")
        prev = (t, a, b)
    return ex


def wmin(pk, a, b, k):
    v = [p[k] for p in pk if a <= p[0] < b and p[1]]
    return min(v) if v else None


def wshare(pk, a, b):
    rows = [p for p in pk if a <= p[0] < b]
    if not rows:
        return None
    ul = sum(1 for p in rows if p[1] and p[2] <= 10) / len(rows)
    dl = sum(1 for p in rows if p[1] and p[3] <= 10) / len(rows)
    return 100 * min(ul, dl)


def in_any(t, iv):
    return any(a <= t < b for a, b in iv)


TUNING = {"c1-delay-b0-20261208-125213", "c1-delay-b0-20261208-140216", "c1-delay-b0-20261208-140517",
          "c1-delay-ctrl-20261208-124912", "c1-delay-ctrl-20261208-135311", "c1-delay-ctrl-20261208-135612",
          "c1-delay-ctrl-20261208-135914"}   # runs of the 643 tuning windows (minrule.py)
UL_SHIFT = None   # (t_from, t_to, ms): synthetic UL-only delay on a good path, sets the slow truth


def replay(run):
    t0 = float(open(f"{run}/kpi.txt").readline().split()[0].split("=")[1])
    base = os.path.basename(run).split("-2026")[0]
    name = max((k for k in TRUTH if base.startswith(k + "-")), key=len)
    mode = base[len(name) + 1:]
    slow, fault = TRUTH[name]
    if UL_SHIFT:
        slow, fault = [UL_SHIFT[:2]], []
    end = int(float(open(f"{run}/kpi.txt").readline().split()[1].split("=")[1]) - t0)
    rob = load(f"{run}/robot-irtt.json", t0)
    if UL_SHIFT:
        a, b, d = UL_SHIFT
        rob = [(p[0], p[1], p[2] + d if p[1] and a <= p[0] < b else p[2], p[3]) for p in rob]
    ref_ul, ref_dl = wmin(rob, 0, 20, 2), wmin(rob, 0, 20, 3)
    ex = exits(run, t0)
    if UL_SHIFT:
        ex = {k: "a" for k in range(0, 400)}   # good path all the time (static: PSA-B), treat as the judged exit
    changes = [a for a, b in slow + fault] + [b for a, b in slow + fault]
    moves = []
    if os.path.exists(f"{run}/ctrl-ti.log"):
        moves = [float(l.split()[0]) - t0 for l in open(f"{run}/ctrl-ti.log") if l.strip()]
    res = {"run": os.path.basename(run), "mode": mode, "ref": (round(ref_ul, 2), round(ref_dl, 2))}
    for rule in ("old", "new3", "new5"):
        ulw = {"new3": 3, "new5": 5}.get(rule, 0)
        streak, false_mv, detect, judged, flagged_good = 0, 0, None, 0, 0
        for t in range(6, min(end, TL_END[name]) + 1):   # window ends at t; from 6 s: the 5 s UL window is full
            share = wshare(rob, t - 1, t)
            f = share is not None and share < 50
            if ulw:
                dmin, umin = wmin(rob, t - 1, t, 3), wmin(rob, t - ulw, t, 2)
                f = f or (dmin is not None and dmin > ref_dl + 1) or (umin is not None and umin > ref_ul + 3)
            on = ex.get(t - 1, "")
            # same exclusion for all rules: 5 s (longest UL window) + SETTLE after a phase change or a move
            near = any(-1 <= t - c <= SETTLE + 5 for c in changes + moves)
            if any(a <= t - 1 < b + SETTLE + 5 for a, b in fault):
                streak = 0; continue       # fault phase: C3 case, not C1
            streak = streak + 1 if f else 0
            truth_slow = on == "a" and in_any(t - 1, slow)
            # detection: first 3-in-a-row within 20 s after the start of a slow phase, robot on PSA-A
            for a, b in slow:
                if a < t <= a + 20 and in_any(t - 1, [(a, b)]) and truth_slow and streak >= 3 and detect is None:
                    detect = t - a
            if near:
                continue
            judged += 1
            if not truth_slow:
                flagged_good += f
                if streak == 3:
                    false_mv += 1
        res[rule] = {"judged": judged, "flagged_good": flagged_good, "false_moves": false_mv, "detect_s": detect}
    # C4 replay on the probe (ctrl runs only)
    if os.path.exists(f"{run}/probe-irtt.json"):
        prb = load(f"{run}/probe-irtt.json", t0)
        pul, pdl = wmin(prb, 0, 20, 2), wmin(prb, 0, 20, 3)
        for rule in ("old", "new"):
            since, fires = None, []
            for t in range(25, end):
                rows = [p for p in prb if t - 5 < p[0] <= t]
                good = [p for p in rows if p[1]]
                if len(rows) < 40 or not good:
                    since = None; continue
                if rule == "old":
                    c = min(sum(p[2] <= 10 for p in good), sum(p[3] <= 10 for p in good)) / len(rows) >= 0.70
                else:
                    c = min(p[3] for p in good) <= pdl + 1 and min(p[2] for p in good) <= pul + 3
                since = (since if since is not None else t) if c else None
                if since is not None and t - since >= 10:
                    fires.append(t); since = None
            ends = [b for a, b in slow]
            false_r = [t for t in fires if in_any(t, slow)]
            ret = {e: next((t - e for t in fires if t >= e), None) for e in ends}
            res["c4_" + rule] = {"false_returns": false_r, "return_after_s": ret}
    return res


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--ul-shift":       # --ul-shift <ms>: UL-only +ms in 20..70 s on good-path runs
        UL_SHIFT = (20, 70, float(args[1])); args = args[2:]
    for r in args:
        try:
            x = replay(r.rstrip("/"))
        except Exception as e:
            print(r, "ERROR", e); continue
        line = ("T " if x["run"] in TUNING else "  ") + f"{x['run']:38s} ref UL/DL {x['ref'][0]:5.2f}/{x['ref'][1]:5.2f}"
        for rule in ("old", "new3", "new5"):
            y = x[rule]
            line += f" | C1 {rule}: judged {y['judged']:3d} flagged-good {y['flagged_good']:3d} false {y['false_moves']} detect {y['detect_s']}"
        if "c4_old" in x:
            line += f" | C4 old {x['c4_old']['return_after_s']} false {len(x['c4_old']['false_returns'])}, new {x['c4_new']['return_after_s']} false {len(x['c4_new']['false_returns'])}"
        print(line)
