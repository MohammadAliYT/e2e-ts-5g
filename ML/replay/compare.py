#!/usr/bin/env python3
"""Step 3 of the offline replay with and without the ML advice: the moves. Offline, Python 3 standard library only.

  python3 ML/replay/compare.py [--dir ML/data/replay-advice]

Move = a handover that was sent (ran_decide.csv, sent = 1) or a PSA change with result ok (decisions.csv). Two moves are the same
move if UE, kind and target are the same and they are at most 10 s apart (the nearest pair first).
  check  the replay against the recording: moves in the same second, in another second (per rule), missing, extra
  A      the joint-new runs, advice added: moves that come earlier or later, missing, extra. Maximum gain: the seconds between
         the earlier and the old move in which a UE was bad, in % of all seconds (mean of the timeline means). The recorded
         network does not react to the replay, so this is an upper limit and not a KPI.
  B      the joint-ml runs, advice removed: moves up to the first difference. After it the recording holds a move that the
         replay did not make, so the later moves do not count.
  C      how many seconds in a row before each late handover and C1 move of UE2 the warning (with a cause that the rule uses)
         was there, and the bad seconds of UE2 in that time"""
import argparse
import collections
import csv
import os
from statistics import mean, median

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
RUNS = os.path.join(ROOT, "results", "joint")
WIN_S = 10
USES = {"late": ("radio", "both"), "C1": ("core", "both")}      # Joint/ctrl/joint_rules/ml_advice.py
Move = collections.namedtuple("Move", "t ue kind target rule ml")


def table(path):
    with open(path) as f:
        yield from csv.DictReader(ln for ln in f if not ln.startswith("#"))


def moves(d):
    m = [Move(float(r["t_ctrl"]), "UE" + r["cu_ue_id"], "handover", "DU" + r["target_du"], r["rule"], "ML warning" in r["reason"])
         for r in table(os.path.join(d, "ran_decide.csv")) if r["sent"] == "1"]
    m += [Move(float(r["t"]), {"rob": "UE2", "cam": "UE1"}[r["flow"]], "PSA", r["target"] or "a", r["rule"], "ML warning" in r["reason"])
          for r in table(os.path.join(d, "decisions.csv")) if r["action"] in ("MOVE", "RETURN") and r["result"] == "ok"]
    return sorted(m)


def match(a, b):
    """Pairs of the same move, the rest of a, the rest of b."""
    c = sorted((abs(x.t - y.t), i, j) for i, x in enumerate(a) for j, y in enumerate(b) if x[1:4] == y[1:4] and abs(x.t - y.t) <= WIN_S)
    ua, ub, pairs = set(), set(), []
    for _, i, j in c:
        if i not in ua and j not in ub:
            ua.add(i)
            ub.add(j)
            pairs.append((a[i], b[j]))
    return pairs, [x for i, x in enumerate(a) if i not in ua], [y for j, y in enumerate(b) if j not in ub]


def count(items):
    return ", ".join(f"{k}: {n}" for k, n in sorted(collections.Counter(items).items())) or "-"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "ML", "data", "replay-advice"))
    d = os.path.abspath(ap.parse_args().dir)
    bad, scen = collections.defaultdict(dict), {}
    for r in table(os.path.join(d, "table.csv")):
        bad[r["meta_run"]][int(r["meta_sec"]), int(r["ue"])] = r["y_bad_now"] == "1"
        scen[r["meta_run"]] = r["meta_scenario"]
    new = sorted(r for r in scen if "-joint-new-" in r)
    ml = sorted(r for r in scen if "-joint-ml-" in r)

    def out(version, run):
        return moves(os.path.join(d, "out", version, run))

    for name, runs, version in (("joint-new, no advice", new, "off"), ("joint-ml, recorded advice", ml, "recorded")):
        n, same, other, miss, extra = 0, 0, [], 0, 0
        for r in runs:
            rec = moves(os.path.join(RUNS, r))
            p, a, b = match(rec, out(version, r))
            n, miss, extra = n + len(rec), miss + len(a), extra + len(b)
            same += sum(abs(x.t - y.t) <= 0.5 for x, y in p)
            other += [x.rule for x, y in p if abs(x.t - y.t) > 0.5]
        print(f"check {name}: {len(runs)} runs, {n} moves, same second {same}, other second {len(other)} ({count(other)}), "
              f"missing {miss}, extra {extra}")

    print(f"\nA: advice added to {len(new)} joint-new runs, moves by rule: {count(x.rule for r in new for x in out('off', r))}")
    for v in ("live", "heldout", "perfect"):
        early, late, miss, extra, gain = [], 0, 0, 0, collections.defaultdict(list)
        for r in new:
            p, a, b = match(out("off", r), out(v, r))
            miss, extra, saved = miss + len(a), extra + len(b), set()
            for x, y in p:
                if x.t - y.t > 0.5:
                    early.append((round(x.t - y.t), x.rule))
                    saved |= {s for s in range(int(y.t) + 1, int(x.t) + 1) if bad[r].get((s, 1)) or bad[r].get((s, 2))}
                late += y.t - x.t > 0.5
            gain[scen[r]].append(100 * len(saved) / len({s for s, _ in bad[r]}))
        g = {s: mean(x) for s, x in gain.items()}
        print(f"  {v}: earlier {len(early)} (by s: {count(x[0] for x in early)}; by rule: {count(x[1] for x in early)}), later {late}, "
              f"missing {miss}, extra {extra}, maximum gain {mean(g.values()):.2f} points (highest timeline {max(g.values()):.2f})")

    equal, n, same, lead = 0, 0, 0, []
    for r in ml:
        on, off = out("recorded", r), out("off", r)
        for i, x in enumerate(on):
            n += 1
            if i < len(off) and off[i][1:4] == x[1:4] and abs(off[i].t - x.t) <= 0.5:
                same += 1
                continue
            q = [y.t for y in off if y[1:4] == x[1:4] and y.t > x.t]
            lead.append(f"{round(q[0] - x.t)} s later" if q else "not made")
            break
        else:
            equal += 1
    print(f"\nB: advice removed from {len(ml)} joint-ml runs: {equal} runs the same, {same} of {n} moves the same, first difference: {count(lead)}")

    print("\nC: warning before the move of UE2 in the joint-new runs")
    for v in ("live", "heldout"):
        sec, bad_s = collections.defaultdict(list), collections.Counter()
        for r in new:
            alarm = {int(a["sec"]): a["cause"] for a in table(os.path.join(d, "adv", v, r, "ml_advice.csv")) if a["ue"] == "2" and a["alarm"] == "1"}
            for m in out("off", r):
                if m.ue == "UE2" and m.rule in USES:
                    s, k = int(m.t), 0
                    while alarm.get(s - k - 1) in USES[m.rule]:
                        k += 1
                    sec[m.rule].append(k)
                    bad_s[m.rule] += sum(bad[r].get((x, 2), False) for x in range(s - k + 1, s + 1))
        for rule, k in sorted(sec.items()):
            print(f"  {v}, {rule}: {len(k)} moves, {sum(x > 0 for x in k)} with a warning before, median {median(k):g} s, UE2 bad in that time {bad_s[rule]} s")
    print(f"  all seconds of these runs: {sum(len({s for s, _ in bad[r]}) for r in new)}")


if __name__ == "__main__":
    main()
