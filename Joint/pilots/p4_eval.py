#!/usr/bin/env python3
"""Evaluation of pilot P4.  p4_eval.py <ran.csv> <cu.out> <UE1 log> <UE2 log> <t0> <end in s>
P4a  the CU started with the limit 60 dB
P4b  the test was hard enough: UE1 reported DU2 at least 8 dB stronger (the old limit) in 5 seconds or more
P4c  no handover: no fallback in the CU log, no handover in the UE logs
P4d  the neighbour signal is recorded for both UEs in 80 % of the seconds (UE1: until it loses its link)
Lines with "#" are information."""
import csv
import re
import sys

OLD, NEW = 8, 60


def gaps(path, t0, end):
    """CU UE ID -> {second since t0: RSRP of the neighbour minus RSRP of the serving cell}, reports younger than 2 s"""
    out = {"1": {}, "2": {}}
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                t = float(r["t_unix"]) - t0
                if 0 <= t <= end and float(r["nb_age_ms"]) <= 2000 and r["cu_ue_id"] in out:
                    out[r["cu_ue_id"]][int(t)] = float(r["nb_rsrp_dbm"]) - float(r["srv_rsrp_dbm"])
            except (TypeError, ValueError):   # empty field: no report
                continue
    return out


def fallbacks(text):
    """Handovers that the CU started by itself (as tools/scenario.sh cu_fallbacks, plus the periodical lines)."""
    single = re.findall(r"a3-report-only\] UE \d+ (?:A3|periodical): .*: (fallback, .*)", text)
    count = sum(int(n) for n in re.findall(r"a3-report-only\] UE \d+ periodical checks.*?\bfallback (\d+)", text))
    return single, count


def events(text, what, t0):
    """Times (s since t0) of the lines with <what>; None if a line has no time stamp."""
    out = []
    for line in text.splitlines():
        if what in line:
            m = re.search(r"(\d{10}\.\d+)", line)
            out.append(float(m[1]) - t0 if m else None)
    return out


def main():
    def read(p):
        with open(p, errors="replace") as f:
            return f.read()
    ran, cu, ue1, ue2 = sys.argv[1], read(sys.argv[2]), read(sys.argv[3]), read(sys.argv[4])
    t0, end = float(sys.argv[5]), float(sys.argv[6])

    def res(name, ok, text):
        print(name, "PASS" if ok else "FAIL", text)
    m = re.search(r"a3-report-only\] on: .*neighbour stronger by >= (\d+) dB", cu)
    res("P4a", m is not None and int(m[1]) == NEW, f"CU limit at start: {m[1] if m else 'not found'} dB (want {NEW})")
    g = gaps(ran, t0, end)
    hard = sorted(t for t, v in g["1"].items() if v >= OLD)
    top = max(g["1"].values(), default=float("nan"))
    res("P4b", len(hard) >= 5, f"UE1: DU2 stronger by {OLD} dB or more in {len(hard)} s (want >= 5), largest {top:.0f} dB")
    single, count = fallbacks(cu)
    ho = [len(events(u, "Processing reconfigurationWithSync", t0)) for u in (ue1, ue2)]
    res("P4c", not single and count == 0 and ho == [0, 0],
        f"CU fallbacks {max(len(single), count)}, handovers UE1 {ho[0]} UE2 {ho[1]} (want 0)")
    lost = [events(u, "Initiating RRC re-establishment", t0) for u in (ue1, ue2)]
    first = [x for x in lost[0] if x is not None]
    until = min(first + [end])
    n1, n2 = sum(t < until for t in g["1"]), len(g["2"])
    res("P4d", n1 >= 0.8 * until and n2 >= 0.8 * end,
        f"neighbour signal: UE1 {n1} of {until:.0f} s, UE2 {n2} of {end:.0f} s (want >= 80 %)")
    for s in single:
        print("# CU:", s)
    for u, x in zip(("UE1", "UE2"), lost):
        print(f"# {u} connection lost and set up again by the UE:",
              ", ".join("?" if t is None else f"{t:.0f} s" for t in x) or "never")


if __name__ == "__main__":
    main()
