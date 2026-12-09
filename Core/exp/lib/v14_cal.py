#!/usr/bin/env python3
"""Check V14 (mode ctrl): the calibration window of the controller is clean (approved by Ali on 8 Dec;
notes/phase5-stage5-core-ctrl.md section 8). The run is valid only if all items pass:
  a  the timeline has no step before cal_s, and the start value of the N9 delay is 0 ms
  b  robot: at least 99 % of the packets in the calibration sequence range have a reply, and the range has at
     least 90 % of the packets of cal_s; probe: at least 95 % and 90 %
  c  robot uplink on PSA-A for at least 99 % of its packets in t0 .. t0 + cal_s (counters.csv)
  d  reference UL and DL of robot and probe (irtt JSON, calibration sequence range) not more than 3.0 ms
  e  robot: the minimum of the first and of the second half of the range differ by not more than 0.5 ms (DL)
     and 1.0 ms (UL)
  f  the reference of the controller (ctrl.log calibration line, Core/ctrl/core_ctrl.py) is equal to the
     reference from the irtt JSON within 0.1 ms
Usage: v14_cal.py <run dir> <t0> <first step time s> <N9 start delay ms> [cal_s]
Output: one line with the values; exit code 0 = pass, 1 = fail.
irtt JSON (irtt 0.9.0): round_trips[].seqno, .lost ("false" = reply), .delay.send / .delay.receive (ns, UL / DL
one-way); config.params.interval (ns).
"""
import json
import os
import re
import sys

REF_MAX_MS, STAB_DL_MS, STAB_UL_MS, EQ_MS = 3.0, 0.5, 1.0, 0.1


def cal_line(path):
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            if line.startswith("core_ctrl: calibration "):
                return dict(re.findall(r"(\w+)=(\S+)", line))
    except FileNotFoundError:
        pass
    return None


def json_part(path, lo, hi):
    """(sent, replies, interval s, UL min, DL min, (UL min, DL min) of the 1st half, of the 2nd half)"""
    j = json.load(open(path))
    rt = [r for r in j["round_trips"] if lo <= r["seqno"] <= hi]
    ok = [r for r in rt if r["lost"] == "false"]
    mid = (lo + hi) / 2

    def mins(rows):
        ul = [r["delay"]["send"] / 1e6 for r in rows if "send" in r["delay"]]
        dl = [r["delay"]["receive"] / 1e6 for r in rows if "receive" in r["delay"]]
        return min(ul, default=None), min(dl, default=None)
    ul, dl = mins(ok)
    return (len(rt), len(ok), j["config"]["params"]["interval"] / 1e9, ul, dl,
            mins([r for r in ok if r["seqno"] <= mid]), mins([r for r in ok if r["seqno"] > mid]))


def counters_share_a(path, t0, t1):
    rows = [ln.split() for ln in open(path)]
    h = rows[0]
    ia, ib = h.index("rob_ul_a"), h.index("rob_ul_b")
    sel = []
    for r in rows[1:]:
        try:
            t = float(r[0])
            if t0 <= t <= t1:
                sel.append((float(r[ia]), float(r[ib])))
        except (ValueError, IndexError):
            continue
    if len(sel) < 2:
        return None
    da, db = sel[-1][0] - sel[0][0], sel[-1][1] - sel[0][1]
    return None if da + db <= 0 else da / (da + db)


def main():
    run, t0, first, n9 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
    cal_s = float(sys.argv[5]) if len(sys.argv) > 5 else 20.0
    fail, txt = [], []
    if first < cal_s or n9 != 0:
        fail.append("a")
    txt.append(f"a: first step {first:g} s, N9 start {n9:g} ms")
    c = cal_line(os.path.join(run, "ctrl.log"))
    if c is None:
        print("no calibration line in ctrl.log: FAIL a-f")
        return 1
    for f, name, min_ok in (("rob", "robot", 0.99), ("prb", "probe", 0.95)):
        try:
            lo, hi = (int(x) for x in c[f + "_seq"].split("-"))
            sent, ok, iv, ul, dl, h1, h2 = json_part(os.path.join(run, f"{'robot' if f == 'rob' else 'probe'}-irtt.json"), lo, hi)
        except (KeyError, ValueError, OSError, json.JSONDecodeError) as e:
            fail.append(f"b-f({f})")
            txt.append(f"{name}: no data ({e})")
            continue
        exp_n = cal_s / iv
        if sent == 0 or ok / sent < min_ok or sent < 0.9 * exp_n:
            fail.append("b")
        txt.append(f"b {name}: {ok}/{sent} replies, {sent} of {exp_n:.0f} packets")
        if ul is None or dl is None or ul > REF_MAX_MS or dl > REF_MAX_MS:
            fail.append("d")
        txt.append(f"d {name} ref UL/DL {ul if ul is None else round(ul, 3)}/{dl if dl is None else round(dl, 3)} ms")
        if f == "rob":
            if None in h1 + h2:
                fail.append("e")
                txt.append("e halves: no data")
            else:
                if abs(h1[1] - h2[1]) > STAB_DL_MS or abs(h1[0] - h2[0]) > STAB_UL_MS:
                    fail.append("e")
                txt.append(f"e halves UL {abs(h1[0] - h2[0]):.2f} DL {abs(h1[1] - h2[1]):.2f} ms")
        try:
            cu, cd = float(c[f + "_ul"]), float(c[f + "_dl"])
        except (KeyError, ValueError):
            cu = cd = None
        if cu is None or ul is None or abs(cu - ul) > EQ_MS or abs(cd - dl) > EQ_MS:
            fail.append("f")
        txt.append(f"f {name} ctrl ref {c.get(f + '_ul')}/{c.get(f + '_dl')} ms")
    share = counters_share_a(os.path.join(run, "counters.csv"), t0, t0 + cal_s)
    if share is None or share < 0.99:
        fail.append("c")
    txt.append(f"c robot UL on PSA-A {'-' if share is None else round(100 * share, 1)} %")
    # failed items first: core-run.sh keeps only the first 80 characters of a FAIL line for summary.csv
    print((f"failed: {' '.join(sorted(set(fail)))}; " if fail else "") + "; ".join(txt))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
