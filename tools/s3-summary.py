#!/usr/bin/env python3
# S3 summary: UL throughput per run of tools/scenario.sh s3 (one line per run, then the mean per mode).
# Traffic window: from 5 s after the first second with UL traffic (sum of both UEs > 1 Mbit/s) to the last
# such second. In each second: UL Mbit/s of UE1 and UE2 from ctrl.csv (RLC, controller view; a lost UE has no
# row: 0). Also: UE2 UL buffer median (kB), load moves and undos from the decision log.
# Only valid runs (summary.csv) count in the mean per mode.
# Usage: python3 -I tools/s3-summary.py [results/scenario] [first run time, e.g. 20261205-1200: older runs out]
import csv, glob, os, statistics, sys

base = sys.argv[1] if len(sys.argv) > 1 else "results/scenario"
since = sys.argv[2] if len(sys.argv) > 2 else ""
valid = {}
for row in csv.DictReader(open(os.path.join(base, "summary.csv"))):
    if row["scenario"] == "s3":
        valid[row["dir"]] = row


def run_stats(d):
    per_t = {}
    buf2 = []
    for r in csv.DictReader(open(os.path.join(d, "ctrl.csv"))):
        if r["cu_ue_id"] not in ("1", "2") or r["ul_mbps"] == "":
            continue
        t = int(r["t_unix"])
        per_t.setdefault(t, {})[r["cu_ue_id"]] = float(r["ul_mbps"])
        if r["cu_ue_id"] == "2" and r.get("ul_buf_bytes_mean"):
            buf2.append((t, float(r["ul_buf_bytes_mean"]) / 1000))
    on = [t for t in sorted(per_t) if sum(per_t[t].values()) > 1.0]
    if not on:
        return None
    t0, t1 = on[0] + 5, on[-1]
    win = range(t0, t1 + 1)
    u1 = [per_t.get(t, {}).get("1", 0.0) for t in win]
    u2 = [per_t.get(t, {}).get("2", 0.0) for t in win]
    b2 = [b for t, b in buf2 if t0 <= t <= t1]
    moves = undos = 0
    dec = os.path.join(d, "ctrl_decide.csv")
    if os.path.exists(dec):
        rows = [l for l in open(dec) if not l.startswith("#")]
        for r in csv.DictReader(rows):
            if r["sent"] == "1" and r["cause"] == "load":
                moves += 1
            if r["sent"] == "1" and r["cause"] == "load-undo":
                undos += 1
    return dict(ue1=statistics.mean(u1), ue2=statistics.mean(u2), total=statistics.mean(u1) + statistics.mean(u2),
                buf2=statistics.median(b2) if b2 else float("nan"), moves=moves, undos=undos, secs=len(win))


per_mode = {}
print("run | valid | UL Mbit/s ue1 ue2 total | ue2 buffer kB | load moves undos | ue2 end")
for d in sorted(glob.glob(os.path.join(base, "s3-*"))):
    name = os.path.basename(d)
    s = run_stats(d) if os.path.exists(os.path.join(d, "ctrl.csv")) else None
    v = valid.get(name)
    if s is None or v is None or name[-15:] < since:
        continue
    print(f"{name} | {v['valid']} | {s['ue1']:5.1f} {s['ue2']:5.1f} {s['total']:5.1f} | {s['buf2']:6.0f} | "
          f"{s['moves']} {s['undos']} | {v['ue2_end']}")
    if v["valid"] == "yes":
        s["lost"] = v["ue2_end"] == "none" or v["ue1_end"] == "none"
        per_mode.setdefault(v["mode"], []).append(s)
print("\nmode | valid runs | mean UL Mbit/s ue1 ue2 total | runs with a UE lost")
for m, runs in sorted(per_mode.items()):
    print(f"{m} | {len(runs)} | {statistics.mean(r['ue1'] for r in runs):5.1f} {statistics.mean(r['ue2'] for r in runs):5.1f} "
          f"{statistics.mean(r['total'] for r in runs):5.1f} | {sum(r['lost'] for r in runs)}")
