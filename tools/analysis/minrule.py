#!/usr/bin/env python3
# Minimum rule of C1: windows and thresholds on the tuning set (notes/phase5-stage5-core-ctrl.md section 7 and line "Tuning set").
# Offline, no lab. Usage: python3 -I tools/analysis/minrule.py     Expected: 643 good windows
import glob, json, os, statistics as st
os.chdir(os.path.join(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."), "results", "core-exp"))
def load(d, f="robot-irtt.json"):
    rt = json.load(open(f"{d}/{f}"))["round_trips"]
    t0 = float(open(f"{d}/kpi.txt").readline().split()[0].split("=")[1])
    for r in rt: r["_t"] = r["timestamps"]["client"]["send"]["wall"] / 1e9 - t0
    return rt, t0
def windows(rt, a, b, w=1.0, shift=0.0):
    out = []
    t = a
    while t + w <= b + 1e-9:
        rows = [r for r in rt if t <= r["_t"] < t + w and r["lost"] == "false"]
        n_all = sum(1 for r in rt if t <= r["_t"] < t + w)
        if len(rows) >= 0.5 * n_all and rows:
            ul = sorted(r["delay"]["send"] / 1e6 + shift for r in rows); dl = sorted(r["delay"]["receive"] / 1e6 + shift for r in rows)
            out.append({"t": t, "ul_min": ul[0], "dl_min": dl[0], "ul_p10": ul[len(ul)//10], "dl_p10": dl[len(dl)//10],
                        "ul_in": 100*sum(x <= 10 for x in ul)/n_all, "dl_in": 100*sum(x <= 10 for x in dl)/n_all})
        t += 1.0
    return out
runs_b0 = sorted(glob.glob("c1-delay-b0-20261208-1*"))[:3]
runs_b0 = [d for d in runs_b0 if open(f"{d}/kpi.txt").read().find("rob_ul_p50") > 0]
runs_ctrl = [d for d in sorted(glob.glob("c1-delay-ctrl-20261208-1*")) if d[-6:] <= "135914"]   # the tuning set of the note
print("runs b0:", runs_b0); print("runs ctrl:", runs_ctrl)
good, slow10, mild5 = [], [], []
refs = {}
for d in runs_b0 + runs_ctrl:
    rt, t0 = load(d)
    ref = windows(rt, 0, 20)
    R = {"ul": min(w["ul_min"] for w in ref), "dl": min(w["dl_min"] for w in ref)}
    refs[d] = R
    segs_good = [(0, 20), (72, 119)] if "b0" in d else None
    if "ctrl" in d:
        ti = [float(l.split()[0]) - t0 for l in open(f"{d}/ctrl-ti.log")]
        segs_good = [(0, 20), (ti[0] + 2, ti[1]), (ti[1] + 2, 119)]
    for a, b in segs_good:
        for w in windows(rt, a, b): good.append((d, R, w))
    for w in windows(rt, 0, 20, shift=5.0): mild5.append((d, R, w))      # A good + 5 ms (fixed netem delay)
    if "b0" in d:
        for w in windows(rt, 21, 70): slow10.append((d, R, w))
print(f"\nwindows: good {len(good)}, A+10 ms (b0) {len(slow10)}, A+5 ms (shifted) {len(mild5)}")
def summ(lst, k, rel=True):
    v = [w[k] - (R[k[:2]] if rel else 0) for _, R, w in lst]
    v.sort(); return f"median {st.median(v):5.2f}  p5 {v[len(v)//20]:5.2f}  p95 {v[int(len(v)*0.95)]:5.2f}  max {v[-1]:5.2f}"
print("\nper-window values minus the run reference (min of 0-20 s), ms:")
for name, lst in (("good", good), ("A+10", slow10), ("A+5", mild5)):
    for k in ("ul_min", "dl_min", "ul_p10", "dl_p10"):
        print(f"  {name:5s} {k:7s} {summ(lst, k)}")
print("\nreferences (ms):", {d.split('-20261208-')[1]: (round(R['ul'], 2), round(R['dl'], 2)) for d, R in refs.items()})
def flag_min(R, w, X): return (w["ul_min"] - R["ul"] > X) or (w["dl_min"] - R["dl"] > X)
def flag_dl90(R, w, X=None): return w["dl_in"] < 90
def flag_worst50(R, w, X=None): return min(w["ul_in"], w["dl_in"]) < 50
def events(lst, f, X):   # 3 flagged windows in a row (per run) -> one move
    ev = 0; byrun = {}
    for d, R, w in lst: byrun.setdefault(d, []).append(f(R, w, X))
    for fl in byrun.values():
        c = 0
        for x in fl:
            c = c + 1 if x else 0
            if c == 3: ev += 1
    return ev, sum(sum(v) for v in byrun.values())
print("\nrule                      flagged good  false moves (good, %d min)   flagged A+10    flagged A+5" % (len(good) // 60))
for name, f, X in (("worst share < 50 % (now)", flag_worst50, None), ("DL share < 90 %", flag_dl90, None),
                   ("min > ref + 1 ms", flag_min, 1.0), ("min > ref + 2 ms", flag_min, 2.0), ("min > ref + 3 ms", flag_min, 3.0)):
    eg, fg = events(good, f, X); _, f10 = events(slow10, f, X); _, f5 = events(mild5, f, X)
    print(f"  {name:24s} {fg:4d}/{len(good)}   {eg:3d}                         {f10:4d}/{len(slow10)}      {f5:4d}/{len(mild5)}")

print("\n--- per-direction rules; slowdown cases built by a fixed shift of the good A windows (0-20 s) ---")
def win_lists(shift_ul, shift_dl, wlen):
    lst = []
    for d in runs_b0 + runs_ctrl:
        rt, t0 = load(d)
        for r in rt:
            if r["lost"] == "false":
                r["delay"] = dict(r["delay"])
        W = []
        t = 0.0
        while t + wlen <= 20 + 1e-9:
            rows = [r for r in rt if t <= r["_t"] < t + wlen and r["lost"] == "false"]
            if rows:
                W.append({"ul_min": min(r["delay"]["send"] for r in rows) / 1e6 + shift_ul,
                          "dl_min": min(r["delay"]["receive"] for r in rows) / 1e6 + shift_dl})
            t += 1.0
        lst.append((d, refs[d], W))
    return lst
def good_lists(wlen):
    lst = []
    for d in runs_b0 + runs_ctrl:
        rt, t0 = load(d)
        if "b0" in d: segs = [(0, 20), (72, 119)]
        else:
            ti = [float(l.split()[0]) - t0 for l in open(f"{d}/ctrl-ti.log")]
            segs = [(0, 20), (ti[0] + 2, ti[1]), (ti[1] + 2, 119)]
        W = []
        for a, b in segs:
            t = a
            while t + wlen <= b + 1e-9:
                rows = [r for r in rt if t <= r["_t"] < t + wlen and r["lost"] == "false"]
                if rows:
                    W.append({"ul_min": min(r["delay"]["send"] for r in rows) / 1e6, "dl_min": min(r["delay"]["receive"] for r in rows) / 1e6})
                t += 1.0
            W.append(None)   # segment break
        lst.append((d, refs[d], W))
    return lst
def count(lst, xul, xdl):
    flagged = total = moves = 0
    for d, R, W in lst:
        c = 0
        for w in W:
            if w is None: c = 0; continue
            total += 1
            f = (xul is not None and w["ul_min"] - R["ul"] > xul) or (xdl is not None and w["dl_min"] - R["dl"] > xdl)
            flagged += f; c = c + 1 if f else 0
            if c == 3: moves += 1
    return flagged, total, moves
for wlen in (1.0, 3.0):
    G = good_lists(wlen)
    print(f"\nwindow {wlen:.0f} s (min over {int(wlen*100)} packets), step 1 s, 3 flagged windows in a row = move")
    print("  rule                       good: flagged / false moves    detected (share of flagged windows) for slowdown of")
    print("                                                            sym+2   sym+3   sym+5   UL-only+3  UL-only+5  DL-only+3")
    for name, xul, xdl in (("DL min > ref+1 ms", None, 1.0), ("UL min > ref+3 ms", 3.0, None), ("UL min > ref+5 ms", 5.0, None),
                           ("DL+1 or UL+5 ms", 5.0, 1.0), ("DL+1 or UL+3 ms", 3.0, 1.0)):
        fg, tg, mg = count(G, xul, xdl)
        cells = []
        for su, sd in ((2, 2), (3, 3), (5, 5), (3, 0), (5, 0), (0, 3)):
            f, t, _ = count(win_lists(su, sd, wlen), xul, xdl); cells.append(f"{100*f/t:5.0f}%")
        print(f"  {name:24s}   {fg:4d}/{tg:4d} / {mg:3d}               " + "   ".join(cells))
