#!/usr/bin/env python3
# W8 load pre-test summary: one line per point of one load-pretest.sh run.
# For each point it takes the controller CSV rows from start + 5 s to end - 2 s and prints:
#   per UE: DL throughput (controller, RLC), received rate (iperf3, at the UE), DL MCS, DL BLER, DL head-of-line delay;
#   per DU: cell DL PRB use; total received rate; re-establishments during the point.
# Then, per gap and rate: total controller DL throughput A - B (positive = the load move helps).
# The iperf3 received rate is shown, but not used: under overload iperf3 does not count the packets still
# queued, so it shows about the offered rate. A point is "invalid" if UE2 is not on the DU of its config
# (A: du2, B: du1) at start and end, if a UE had a re-establishment, or if the hub rt was below 0.98.
# It also prints the hub real-time factor: the range over the run, and the minimum per point (rt.txt lines inside
# the point). A point with rt below 0.98 is invalid (W4 rule).
# DIR=ul in the run's settings.txt (UL version of W8): UL throughput, UL MCS, UL BLER, PUSCH SNR and cell UL PRB
# use instead of the DL values (no UL head-of-line delay: the controller has no UL buffer report).
# Usage: python3 -I tools/load-summary.py [run folder]   (default: results/load/latest)
import csv, glob, os, re, sys, time
from statistics import mean


def num(v):
    """Return the value as float, or None if the field is empty."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def avg(rows, key):
    """Return the mean of one column, or NaN if there are no values."""
    vals = [num(r[key]) for r in rows if num(r[key]) is not None]
    return mean(vals) if vals else float("nan")


def received(run, cfg, gap, rate, ue):
    """Return the received rate in Mbit/s from the traffic.sh output, or NaN."""
    path = os.path.join(run, f"traffic-{cfg}-{gap}-{rate}-ue{ue}.txt")
    try:
        m = re.search(r"received ([0-9.]+) Mbit/s", open(path).read())
    except OSError:
        return float("nan")
    return float(m.group(1)) if m else float("nan")


def rt_range(run):
    """Return 'min-max (n lines)' of the hub real-time factor, or 'n/a'."""
    try:
        vals = [float(m.group(1)) for line in open(os.path.join(run, "rt.txt"))
                for m in [re.search(r"rt\s*=?\s*([0-9.]+)", line)] if m]
    except OSError:
        vals = []
    return f"{min(vals):.3f}-{max(vals):.3f} ({len(vals)} lines)" if vals else "n/a"


def rt_samples(run):
    """Return [(unix time, rt)] from rt.txt. The line has only the clock time; the date comes from the run folder."""
    m = re.search(r"run-(\d{8})-", os.path.basename(os.path.normpath(os.path.realpath(run))))
    if not m:
        return []
    out = []
    try:
        for line in open(os.path.join(run, "rt.txt")):
            t = re.match(r"(\d\d:\d\d:\d\d)(\.\d+)?\s.*rt\s*([0-9.]+)", line)
            if t:
                unix = time.mktime(time.strptime(m.group(1) + t.group(1), "%Y%m%d%H:%M:%S"))
                out.append((unix + float(t.group(2) or 0), float(t.group(3))))
    except OSError:
        pass
    return out


def direction(run):
    """Return 'dl' or 'ul' from settings.txt (runs before 4 Dec have no DIR line: dl)."""
    try:
        for line in open(os.path.join(run, "settings.txt")):
            if line.startswith("DIR="):
                return line.strip().split("=", 1)[1]
    except OSError:
        pass
    return "dl"


def main(run):
    d = direction(run)
    rows = list(csv.DictReader(open(os.path.join(run, "ctrl.csv"))))
    points = list(csv.DictReader(open(os.path.join(run, "points.csv"))))
    print(f"run {run}   direction {d.upper()}   hub rt {rt_range(run)}")
    last = "hol ms" if d == "dl" else "pusch snr dB"
    print(f"cfg gap rate | ue: ctrl/recv Mbit/s, mcs, bler, {last} | DU PRB {d.upper()} % | total ctrl | reest ue1/ue2 | serving end | rt min")
    total = {}
    rts = rt_samples(run)
    for p in points:
        t0, t1 = float(p["t_start"]) + 5, float(p["t_end"]) - 2
        win = [r for r in rows if t0 <= (num(r["t_unix"]) or 0) <= t1]
        line = f"{p['cfg']:>3} {p['gap_db']:>3} {p['rate']:>4} |"
        ctrl_sum = 0.0
        for ue in ("1", "2"):
            u = [r for r in win if r["cu_ue_id"] == ue]
            rec = received(run, p["cfg"], p["gap_db"], p["rate"], ue)
            ctrl_sum += avg(u, f"{d}_mbps")
            extra = (f"hol {avg(u, 'dl_hol_us_mean') / 1000:6.1f}" if d == "dl" else f"snr {avg(u, 'pusch_snr'):5.1f}")
            line += (f" ue{ue} {avg(u, f'{d}_mbps'):5.1f}/{rec:5.1f} mcs {avg(u, f'{d}_mcs'):4.1f}"
                     f" bler {avg(u, f'{d}_bler'):.2f} {extra} |")
        for du in sorted({r["du"] for r in win}):
            line += f" DU{du} {avg([r for r in win if r['du'] == du], f'cell_prb_{d}'):3.0f}"
        want = "du2" if p["cfg"] == "A" else "du1"
        # an rt line covers the 10 s before its time stamp: use the lines from start + 10 s to end + 10 s
        rt_in = [v for t, v in rts if float(p["t_start"]) + 10 <= t <= float(p["t_end"]) + 10]
        rt_min = min(rt_in) if rt_in else float("nan")
        valid = (rt_min >= 0.98 and p["ue2_du_start"] == want and p["ue2_du_end"] == want and p["ue1_du_end"] == "du1"
                 and p["ue1_reest"] == "0" and p["ue2_reest"] == "0")
        line += (f" | {ctrl_sum:5.1f} | {p['ue1_reest']}/{p['ue2_reest']}"
                 f" | ue1 {p['ue1_du_end']} ue2 {p['ue2_du_end']} | rt {rt_min:.3f}{'' if valid else '  INVALID'}")
        print(line)
        if valid:
            total[(p["cfg"], p["gap_db"], p["rate"])] = ctrl_sum
    print(f"\ngap rate | total ctrl {d.upper()} A  B  A-B (Mbit/s, positive = load move helps; valid points only)")
    for (cfg, gap, rate), a in sorted(total.items(), key=lambda k: (float(k[0][1]), k[0][2])):
        if cfg != "A" or ("B", gap, rate) not in total:
            continue
        b = total[("B", gap, rate)]
        print(f"{gap:>3} {rate:>4} | {a:5.1f} {b:5.1f} {a - b:+5.1f}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "results", "load", "latest"))
