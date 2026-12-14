#!/usr/bin/env python3
"""Checks of pilot P3: echo time of each exit per phase.  p3_eval.py <run folder> <N9 delay in ms> [PSA with the delay: a (default) | b]
Reads echo-<phase>.csv (gtpu_echo.py). One line per check: "P3x PASS|FAIL <detail>"; lines with "#" are information."""
import csv
import statistics
import sys

PHASES = ("idle", "load", "n9", "n9off", "full")


def check(med, lost, delay, psa="a"):
    """med, lost: {(phase, exit): value}; psa: the PSA with the delay. Returns a list of (name, ok, text)."""
    d = {x: med["n9", x] - med["load", x] for x in "ab"}
    other = "ab".replace(psa, "")
    back = med["n9off", psa] - med["load", psa]
    load = max(abs(med["load", x] - med["idle", x]) for x in "ab")
    worst = max(v for (p, _), v in lost.items() if p != "full")
    return [
        ("P3a", worst < 1, f"lost echoes at most {worst:.1f} % in each phase (< 1 %)"),
        ("P3b", abs(d[psa] - delay) <= 2, f"PSA-{psa.upper()}: {d[psa]:+.2f} ms with {delay:g} ms N9 delay (want {delay:g} +- 2; "
                                          f"about {2 * delay:g} = the response is delayed too)"),
        ("P3c", abs(d[other]) <= 1, f"PSA-{other.upper()}: {d[other]:+.2f} ms in the same phase (want 0 +- 1)"),
        ("P3d", abs(back) <= 1, f"PSA-{psa.upper()} after the delay: {back:+.2f} ms (want 0 +- 1)"),
        ("P3e", load <= 1, f"effect of the UE traffic: at most {load:.2f} ms (want <= 1)"),
    ]


def main():
    run, delay, psa = sys.argv[1], float(sys.argv[2]), (sys.argv[3:] or ["a"])[0]
    med, lost = {}, {}
    for p in PHASES:
        rows = list(csv.DictReader(open(f"{run}/echo-{p}.csv")))
        for x in "ab":
            r = [q["rtt_ms"] for q in rows if q["exit"] == x]
            v = sorted(float(q) for q in r if q)
            if not v:
                print(f"P3a FAIL no echo response from PSA-{x.upper()} in phase {p}")
                return
            med[p, x], lost[p, x] = statistics.median(v), 100 * (len(r) - len(v)) / len(r)
            print(f"# {p:6s} PSA-{x.upper()}: n {len(r)} lost {len(r) - len(v)} min {v[0]:.2f} "
                  f"median {med[p, x]:.2f} p95 {v[int(0.95 * (len(v) - 1))]:.2f} max {v[-1]:.2f} ms")
    for name, ok, text in check(med, lost, delay, psa):
        print(name, "PASS" if ok else "FAIL", text)
    print(f"# PSA-A full (3 Mbit/s limit on N6, UE1 sends 4 Mbit/s): {med['full', 'a'] - med['load', 'a']:+.2f} ms. "
          "Expected about 0: the echo does not see the N6 queue; rule C2 covers it")


if __name__ == "__main__":
    main()
