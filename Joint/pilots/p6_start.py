#!/usr/bin/env python3
"""Pilot P6 (p6-start-compare.sh): does the UE find its neighbour cell worse with the repaired CU? Reads the logs of each start.

  one <folder>         one line for the console: start state and time to the neighbour cell of both UEs
  eval <folder> <n>    table starts.csv, the numbers of both CUs, and the line "P6 ok|FAIL ..." (n = wanted starts of each CU)

Values of one UE log (lines of upstream/oai with oai-ue-neigh-known-pci.patch, E2E_NEIGH_DIAG=1):
  add_s   time from "neighbour diag lines on" to "neighbour PCI n ADDED"; empty = not found while the start was observed
  checks  logged checks (every 5th check) in the first EARLY_S seconds, before the cell was added
  false   of these: the search found a signal at some position ("search pos" 0 or more), but not the cell
A start failed if one UE did not find its neighbour cell in time (the runner then repeats the run).
Decision (fixed before the pilot): the CUs differ if the repaired CU has more failed starts (Fisher, one-sided) or a larger share of
false hits (permutation of the starts, one-sided) with p < 0.05 each. "No difference shown" is not a proof that they are equal."""
import csv
import math
import os
import random
import re
import sys

EARLY_S = 0.6       # as the analysis of the runs of 13 and 14 Dec: old CU 3.5 %, repaired CU 7.7 % false hits
P_LIMIT = 0.05
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_T = r"^(\d{10}\.\d+) .*"
_ON = re.compile(_T + r"neighbour diag lines on", re.M)
_ADD = re.compile(_T + r"neighbour PCI \d+ ADDED", re.M)
_MISS = re.compile(_T + r"not detected \(\d+ so far\).*search pos (-?\d+)", re.M)


def parse(path):
    """dict(add_s, checks, false) of one UE log, or None if the log has no start line."""
    with open(path, errors="replace") as f:
        txt = _ANSI.sub("", f.read())
    on, add = _ON.search(txt), _ADD.search(txt)
    if not on:
        return None
    t0 = float(on[1])
    end = min(t0 + EARLY_S, float(add[1]) if add else math.inf)
    pos = [int(m[2]) for m in _MISS.finditer(txt) if t0 <= float(m[1]) < end]
    return {"add_s": float(add[1]) - t0 if add else None, "checks": len(pos), "false": sum(p >= 0 for p in pos)}


def start(folder):
    """One start: dict(dir, cu, state ok | failed | invalid, add1, add2, checks, false). invalid: the lab did not start."""
    cu = os.path.basename(folder).split("-")[1]
    r = {"dir": os.path.basename(folder), "cu": cu, "state": "invalid", "add1": None, "add2": None, "checks": 0, "false": 0}
    if not os.path.exists(os.path.join(folder, "observed")):     # written when the lab is up and the waiting time is over
        return r
    ue = [parse(os.path.join(folder, f"ue{u}.log")) for u in (1, 2)]
    if None in ue:
        return r
    r.update(add1=ue[0]["add_s"], add2=ue[1]["add_s"], checks=ue[0]["checks"] + ue[1]["checks"], false=ue[0]["false"] + ue[1]["false"])
    r["state"] = "failed" if None in (r["add1"], r["add2"]) else "ok"
    return r


def fisher(bad_new, n_new, bad_old, n_old):
    """One-sided p: at least bad_new of the failures fall on the new CU if both CUs are equal."""
    k = bad_new + bad_old
    return sum(math.comb(n_new, i) * math.comb(n_old, k - i) for i in range(bad_new, min(k, n_new) + 1)) / math.comb(n_new + n_old, k)


def share(rows):
    n = sum(r["checks"] for r in rows)
    return sum(r["false"] for r in rows) / n if n else 0.0


def permutation(new, old, rounds=10000):
    """One-sided p: share of false hits of the new CU minus the old CU; whole starts are exchanged (checks of one start are not independent)."""
    rng, rows, seen, real = random.Random(1), new + old, 0, share(new) - share(old)
    for _ in range(rounds):
        rng.shuffle(rows)
        seen += share(rows[:len(new)]) - share(rows[len(new):]) >= real - 1e-12
    return (seen + 1) / (rounds + 1)


def evaluate(rows, want):
    """Returns the text lines; the last one starts with "P6 ok" or "P6 FAIL"."""
    out, good = [], {}
    for cu in ("old", "new"):
        q = good[cu] = [r for r in rows if r["cu"] == cu and r["state"] != "invalid"]
        t = sorted(x for r in q for x in (r["add1"], r["add2"]) if x is not None)
        bad = sum(r["state"] == "failed" for r in q)
        out.append(f"{'lab CU     ' if cu == 'old' else 'repaired CU'}: {len(q)} starts, {bad} failed, false hits {sum(r['false'] for r in q)} of "
                   f"{sum(r['checks'] for r in q)} checks = {100 * share(q):.1f} %, time to find the cell: median {t[len(t) // 2] if t else math.nan:.2f} s, "
                   f"longest {t[-1] if t else math.nan:.1f} s")
    new, old = good["new"], good["old"]
    if min(len(new), len(old)) < max(1, 0.75 * want):
        return out + [f"P6 FAIL too few starts for a decision: {len(old)} and {len(new)} of {want}"]
    pf = fisher(sum(r["state"] == "failed" for r in new), len(new), sum(r["state"] == "failed" for r in old), len(old))
    ps = permutation(list(new), list(old))
    out.append(f"p of the failed starts {pf:.3f}, p of the false hits {ps:.3f} (limit {P_LIMIT} each)")
    differ = [n for n, p in (("failed starts", pf), ("false hits", ps)) if p < P_LIMIT]
    return out + [f"P6 FAIL the repaired CU is worse: {' and '.join(differ)}" if differ else "P6 ok no difference between the CUs shown"]


def main():
    what, folder = sys.argv[1:3]
    if what == "one":
        r, s = start(folder), lambda v: "not found" if v is None else f"{v:.2f} s"
        print(f"{r['state']}" + ("" if r["state"] == "invalid" else f": UE1 {s(r['add1'])}, UE2 {s(r['add2'])}, false hits {r['false']} of {r['checks']}"))
        return
    rows = [start(os.path.join(folder, d)) for d in sorted(os.listdir(folder)) if re.fullmatch(r"\d\d-(old|new)", d)]
    with open(os.path.join(folder, "starts.csv"), "w", newline="", encoding="ascii") as f:
        w = csv.DictWriter(f, list(rows[0]) if rows else ["dir"])
        w.writeheader()
        w.writerows(rows)
    print("\n".join(evaluate(rows, int(sys.argv[3]))))


if __name__ == "__main__":
    main()
