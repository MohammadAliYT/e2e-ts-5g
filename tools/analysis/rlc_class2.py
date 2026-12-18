#!/usr/bin/env python3
# RLC failures in the UE logs (notes/ran-ts-comparison.md section 6). Offline, no lab.
# Usage: python3 -I tools/analysis/rlc_class2.py [only runs before YYYYmmdd-HHMMSS]     (table of the note: 20261206-120700)
# Read-only. Order by line number (4 Dec logs have no time stamps). Class:
#  A = first ack_sn discard before the first max RETX; B = max RETX without discard before; C = discards, no max RETX
# For A with time stamps: gNB PUSCH SNR, UL Mbit/s and UL MCS of that UE (ctrl.csv, cu_ue_id) in the 5 s before max RETX.
import csv, os, re, sys, collections
base = os.path.join(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."), "results", "scenario")
UNTIL = sys.argv[1] if len(sys.argv) > 1 else "99999999-999999"
summ = {r["dir"]: r for r in csv.DictReader(open(os.path.join(base, "summary.csv")))}
ts = re.compile(rb"(\d{10}\.\d{6}) ")
out = []
for d in sorted(os.listdir(base)):
    m = re.match(r"(.+?)-(decide-base|decide|mlb|set1|set5|none)-(2026120[3-6])-\d{6}$", d)
    if not m or d[-15:] >= UNTIL:
        continue
    for ue in ("ue1", "ue2"):
        f = os.path.join(base, d, ue + ".log")
        if not os.path.exists(f):
            continue
        a_ln = mx_ln = None; a_t = mx_t = None; mxb = "-"; n_a = 0
        for i, line in enumerate(open(f, "rb")):
            if b"ack_sn" in line and b"not valid" in line:
                n_a += 1
                if a_ln is None:
                    a_ln = i; t = ts.search(line); a_t = float(t.group(1)) if t else None
            elif b"max RETX reached" in line and mx_ln is None:
                mx_ln = i; t = ts.search(line); mx_t = float(t.group(1)) if t else None
                mxb = line.split(b"reached on ")[-1].strip().decode().replace(" ", "")
        if mx_ln is None and n_a == 0:
            out.append((m.group(1), m.group(2), d, ue, 0, "-", "-", "-", summ.get(d, {}).get("valid", "?"), "")); continue
        c = "A" if (mx_ln is not None and a_ln is not None and a_ln < mx_ln) else ("B" if mx_ln is not None else "C")
        dt = f"{mx_t - a_t:.1f}" if (c == "A" and mx_t and a_t) else "-"
        radio = ""
        if c == "A" and mx_t:
            uid = ue[-1]
            try:
                rs = [r for r in csv.DictReader(open(os.path.join(base, d, "ctrl.csv")))
                      if r["cu_ue_id"] == uid and mx_t - 6 <= int(r["t_unix"]) < mx_t and r["pusch_snr"]]
                radio = " ".join(f"{r['pusch_snr']}/{r['ul_mbps']}/{r['ul_mcs']}" for r in rs)
            except (OSError, KeyError):
                radio = "no ctrl.csv"
        out.append((m.group(1), m.group(2), d, ue, n_a, mxb, dt, c, summ.get(d, {}).get("valid", "?"), radio))
for r in out:
    if r[7] in "AC":
        print(*r)
print()
cnt = collections.defaultdict(collections.Counter)
for r in out:
    cnt[(r[0], r[1])][r[7]] += 1
    cnt[(r[0], r[1])]["logs"] += 1
for k in sorted(cnt):
    c = cnt[k]
    print(f"{k[0]:5} {k[1]:11} logs {c['logs']:3}  A {c['A']}  B {c['B']}  C {c['C']}")
