#!/usr/bin/env python3
"""Evaluation of pilot P1.  p1_eval.py <run folder> <t0> <end in s>
Check P1a: the RAN decision log has a row for each UE in at least 95 % of the seconds (a handover stops the xApp loop
until the CU answers, Controller/xapp/e2e_ctrl/loop/tick.c). Lines with "#" are information: hub rt per 10 s and the
moves of both controllers in time order."""
import csv
import sys
import time


def rows(path):
    with open(path) as f:
        return list(csv.DictReader(x for x in f if not x.startswith("#")))


def rt_lines(path, t0):
    """(seconds since t0, rt) of each hub line. The hub writes local HH:MM:SS.mmm."""
    out = []
    d = time.localtime(t0)
    sod = d.tm_hour * 3600 + d.tm_min * 60 + d.tm_sec + t0 % 1
    for line in open(path):
        w = line.split()
        h, m, s = w[0].split(":")
        t = int(h) * 3600 + int(m) * 60 + float(s) - sod
        out.append((t + 86400 if t < -43200 else t, float(w[3])))
    return out


def moves(ran, core, t0):
    """Moves of both controllers: (seconds since t0, text)."""
    ue = {"rob": "UE2", "cam": "UE1"}
    out = [(float(r["t_unix"]) - t0, f"UE{r['cu_ue_id']} cell -> DU{r['target_du']} ({r['cause']}, xApp)")
           for r in ran if r["sent"] == "1"]
    out += [(float(r["t"]) - t0, f"{ue[r['flow']]} exit -> PSA-{r['target'].upper()} ({r['rule']}, core controller)")
            for r in core if r["rule"] and r["target"]]
    return sorted(out)


def main():
    run, t0, end = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    ran, core = rows(f"{run}/ran_decide.csv"), rows(f"{run}/decisions.csv")
    n = {u: len({r["t_unix"] for r in ran if r["cu_ue_id"] == u and t0 <= float(r["t_unix"]) <= t0 + end})
         for u in ("1", "2")}
    ok = min(n.values()) >= 0.95 * end
    print("P1a", "PASS" if ok else "FAIL", f"RAN decision log: UE1 {n['1']}, UE2 {n['2']} of {end:g} s (>= 95 %)")
    print("# hub rt (end of each 10 s):", " ".join(f"{t:.0f}s:{v:.3f}" for t, v in rt_lines(f"{run}/rt.txt", t0)))
    for t, text in moves(ran, core, t0):
        print(f"# {t:5.1f} s  {text}")


if __name__ == "__main__":
    main()
