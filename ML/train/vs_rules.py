#!/usr/bin/env python3
"""Warning of the model against the moves of the rules. Offline, Python 3 standard library only.

  vs_rules.py <table.csv> <oof_a.csv> [--mode joint-new] [--ue 2] [--alarm alarm|base_alarm] [--runs results/joint]

Problem = a row of bad seconds of one UE (y_bad_now = 1), that starts at second S after a good second.
Warning = the first second w in [S-3, S-1] with alarm = 1 in oof_a.csv (out-of-fold result of ML/train/train.py: the
model did not see this timeline).
Move of the rules = the first confirmed handover or PSA change of the same UE in moves.csv with S-3 <= t <= S+10.
  t < S: the rules moved before the problem was seen (the problem is often the outage of this move). No lead.
  t >= S: the rules reacted to the problem. Only these moves count for the lead.

The controller decides 0.3 s after each second (Joint/ctrl/joint_ctrl.py), so a warning in second w can give a move at
w + 0.3 at the earliest. Lead = time of the rule move - (w + 0.3), if > 0.
Bad seconds before the move: seconds from S to the move (at most the length of the problem). This is the upper limit of
what an earlier move can save. A move also has its own outage (phase 6 note, section 5.1), so the real gain is smaller.
"""
import argparse
import collections
import csv
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("oof")
    ap.add_argument("--mode", default="joint-new")
    ap.add_argument("--ue", type=int, default=2)
    ap.add_argument("--alarm", default="alarm", help="alarm (model) or base_alarm (baseline value)")
    ap.add_argument("--runs", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "joint"))
    a = ap.parse_args()
    ue = str(a.ue)
    bad = collections.defaultdict(dict)                 # run -> sec -> bad now
    scen = {}
    for r in csv.DictReader(open(a.table)):
        if r["meta_mode"] == a.mode and r["ue"] == ue:
            bad[r["meta_run"]][int(r["meta_sec"])] = r["y_bad_now"] == "1"
            scen[r["meta_run"]] = r["meta_scenario"]
    alarm = collections.defaultdict(set)                # run -> secs with a warning
    rows_good = collections.Counter()
    for r in csv.DictReader(open(a.oof)):
        if r["mode"] == a.mode and r["ue"] == ue:
            rows_good[r["run"]] += 1
            if r[a.alarm] == "1":
                alarm[r["run"]].add(int(r["sec"]))
    cnt = collections.Counter()
    leads, saved, per = [], 0, collections.defaultdict(collections.Counter)
    used_alarm = collections.defaultdict(set)
    for run, secs in bad.items():
        moves = [float(m["t"]) for m in csv.DictReader(open(os.path.join(a.runs, run, "moves.csv")))
                 if m["ue"] == f"UE{ue}" and m["result"] == "confirmed"]
        for s in sorted(secs):
            if not secs[s] or secs.get(s - 1) is not False:
                continue
            e = s
            while secs.get(e):
                e += 1                                  # e = first good (or missing) second
            w = [x for x in range(s - 3, s) if x in alarm[run]]
            mv = [t for t in moves if s - 3 <= t <= s + 10]
            sc = scen[run]
            cnt["problems"] += 1
            per[sc]["problems"] += 1
            if w:
                used_alarm[run].update(x for x in range(s - 3, s) if x in alarm[run])
                cnt["warned"] += 1
                per[sc]["warned"] += 1
            if not mv:
                cnt["no move, warned" if w else "no move, no warning"] += 1
                continue
            t = mv[0]
            if t < s:
                cnt["rule moved before the problem"] += 1
                continue
            cnt["rule moved"] += 1     # after the start of the problem
            per[sc]["rule moved"] += 1
            if w and t - (w[0] + 0.3) > 0:
                cnt["rule moved, warning earlier"] += 1
                per[sc]["warning earlier"] += 1
                leads.append(t - (w[0] + 0.3))
                b = max(0, min(e, int(t) + 1) - s)
                saved += b
                per[sc]["bad s before move"] += b
            elif w:
                cnt["rule moved, warning not earlier"] += 1
            else:
                cnt["rule moved, no warning"] += 1
    false = sum(len(alarm[r] - used_alarm[r]) for r in bad)
    minutes = sum(rows_good[r] for r in bad) / 60
    print(f"mode {a.mode}, UE{ue}, warnings from {a.alarm}: {len(bad)} runs, {cnt['problems']} problems")
    for k in ("warned", "rule moved before the problem", "rule moved", "rule moved, warning earlier",
              "rule moved, warning not earlier", "rule moved, no warning", "no move, warned", "no move, no warning"):
        print(f"  {k:<34} {cnt[k]}")
    if leads:
        leads.sort()
        print(f"  lead of the warning before the rule move: median {leads[len(leads) // 2]:.1f} s, "
              f"min {leads[0]:.1f} s, max {leads[-1]:.1f} s")
    print(f"  bad seconds from the start of the problem to the rule move, in problems with an earlier warning: {saved} "
          f"(upper limit of the seconds that an earlier move can save)")
    print(f"  warnings without a problem in the next 3 s: {false} in {minutes:.0f} min of good seconds "
          f"({false / max(minutes, 1e-9):.2f} per min)")
    print("  per timeline: problems / warned / rule moved / warning earlier / bad s before move")
    for sc in sorted(per):
        c = per[sc]
        print(f"    {sc:<24} {c['problems']:>4} {c['warned']:>4} {c['rule moved']:>4} {c['warning earlier']:>4} "
              f"{c['bad s before move']:>4}")


if __name__ == "__main__":
    main()
