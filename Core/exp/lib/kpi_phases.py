#!/usr/bin/env python3
"""KPIs per flow and per timeline phase of one core run (notes/phase5-stage5-two-flow.md section 7).

Usage: kpi_phases.py <run folder> <t0 epoch> <tend epoch> [robot min % (50)] [camera max loss % (5)]
Inputs: <run>/robot-irtt.json, <run>/counters.csv, <run>/timeline.log (phase limits: the times "t=<s>" of the steps),
<run>/ti.log and <run>/ctrl-ti.log (moves).
Output ("key=value" lines, read by Core/exp/core-run.sh; then one "phase" line per phase):
  cam_tput_mbps      camera packets at the DN (both exits) x 1200 bytes (iperf3 -l 1200, tools/traffic.sh) / time
  cam_sent_mbps      camera packets into the PSAs (counters cam_psa_a, cam_psa_b) x 1200 bytes / time
  cam_core_loss_pct  1 - at the DN / into the PSAs: loss between the PSA and the DN (section 4.1); NA without the PSA
                     counters (runs before 9 Dec)
  moves_rob, moves_cam  accepted TI requests (POST 201) and DELETEs (204) of each flow (runner and controller)
  both_ok_pct        combined KPI: share in % of the seconds (counter intervals, about 1 s) in which both flows meet
                     their target: robot UL share within 10 ms >= robot min % (default 50: the C1 limit, the median UL
                     one-way delay is within the deadline) and camera core loss < camera max loss % (default 5). A
                     second without robot packets or without camera packets into the PSAs is left out (both_ok_n:
                     seconds counted). Per-second values of the c2-mixed runs of 9 Dec: robot on a good path p1 54 %,
                     p5 66 %, p50 97 % (UL radio dips); camera core loss on a good exit p99 1.4 %, on a full exit
                     >= 11.9 %.
  phase <from>-<to> s: both_ok_pct, rob_ul_in10, rob_dl_in10 (share in % of the robot packets sent in the phase with a one-way
    delay <= 10 ms; a lost packet is a miss, as tools/irtt-summary.py), rob_on_b (share of the robot UL packets on
    PSA-B), cam_tput_mbps, cam_core_loss_pct, cam_on_b (share of the camera packets at the DN through PSA-B)
Counter values are cumulative (Core/exp/lib/measure.sh m_counters); a phase uses the last row at or before each limit.
The camera throughput of a phase counts from the camera start (the end of the first counter interval with camera
packets at the DN: iperf3 starts in that interval), so the first phase is not low by the start time. Phase
both_ok_pct: only the seconds (counter intervals) that are fully in the phase. A second across a step is in no phase: it
holds part of the state before the step and part of the state after it (notes/phase5-stage5-two-flow.md section 12
item 4; until 10 Dec it counted in the phase before the step). The whole-run both_ok_pct keeps the seconds that start
in t0 to tend (as before 10 Dec), so the values of the runs of 9 Dec stay the same.
"""
import json
import re
import sys

PAYLOAD_B = 1200
DEADLINE_MS = 10.0

run, t0, tend = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
ROB_MIN = float(sys.argv[4]) if len(sys.argv) > 4 else 50.0
CAM_MAX_LOSS = float(sys.argv[5]) if len(sys.argv) > 5 else 5.0


def counters():
    rows = [ln.split() for ln in open(f"{run}/counters.csv")]
    h = rows[0]
    out = []
    for r in rows[1:]:
        if len(r) != len(h):
            continue
        d = {}
        for c, v in zip(h, r):
            try:
                d[c] = float(v)
            except ValueError:
                d[c] = None
        out.append(d)
    return out


def at(rows, t):
    """last row at or before t (the first row if there is none)"""
    best = rows[0]
    for r in rows:
        if r["t"] is not None and r["t"] <= t:
            best = r
    return best


def diff(a, b, c):
    return None if a.get(c) is None or b.get(c) is None else b[c] - a[c]


def fmt(v, nd=1):
    return "NA" if v is None else f"{v:.{nd}f}"


def cam_start(rows):
    """end time of the first counter interval with camera packets at the DN (that interval is partial: iperf3
    starts in it); None: no camera packets"""
    for r0, r1 in zip(rows, rows[1:]):
        d = [diff(r0, r1, f"cam_ul_{x}") for x in "ab"]
        if None not in d and sum(d) > 0:
            return r1["t"]
    return None


def cam(rows, ta, tb):
    cs = cam_start(rows)
    if cs is not None and ta < cs < tb:
        ta = cs
    a, b = at(rows, ta), at(rows, tb)
    dn = [diff(a, b, f"cam_ul_{x}") for x in "ab"]
    psa = [diff(a, b, f"cam_psa_{x}") for x in "ab"]
    dt = (b["t"] or tb) - (a["t"] or ta)
    got = None if None in dn else sum(dn)
    sent = None if None in psa else sum(psa)
    tput = None if got is None or dt <= 0 else got * PAYLOAD_B * 8 / dt / 1e6
    smb = None if sent is None or dt <= 0 else sent * PAYLOAD_B * 8 / dt / 1e6
    loss = None if got is None or not sent else 100.0 * (1 - got / sent)
    on_b = None if got is None or not got else dn[1] / got
    return tput, smb, loss, on_b


def rob_on_b(rows, ta, tb):
    a, b = at(rows, ta), at(rows, tb)
    na, nb = diff(a, b, "rob_ul_a"), diff(a, b, "rob_ul_b")
    return None if na is None or nb is None or na + nb == 0 else nb / (na + nb)


def robot(trips, ta, tb):
    sel = [r for r in trips if ta <= r["timestamps"]["client"]["send"]["wall"] / 1e9 < tb]
    if not sel:
        return None, None
    res = []
    for key in ("send", "receive"):
        met = sum(1 for r in sel if key in r.get("delay", {}) and r["delay"][key] / 1e6 <= DEADLINE_MS)
        res.append(100.0 * met / len(sel))
    return res


def moves():
    flow_of, n = {}, {"rob": 0, "cam": 0}
    lines = []
    for f in ("ti.log", "ctrl-ti.log"):
        try:
            lines += [ln.split() for ln in open(f"{run}/{f}")]
        except OSError:
            pass
    for x in sorted(lines, key=lambda x: float(x[0]) if x and re.match(r"^[0-9.]+$", x[0]) else 0):
        if len(x) >= 5 and x[1] == "POST" and x[3] == "201":
            flow_of[x[4]] = x[2]
            n[x[2]] = n.get(x[2], 0) + 1
        elif len(x) >= 4 and x[1] == "DELETE" and x[3] == "204" and x[2] in flow_of:
            n[flow_of[x[2]]] += 1
    return n


def per_second(rows, trips):
    """(start time, end time, robot UL share within 10 ms %, camera core loss %) for each counter interval"""
    sends = sorted((r["timestamps"]["client"]["send"]["wall"] / 1e9, "send" in r.get("delay", {}) and
                    r["delay"]["send"] / 1e6 <= DEADLINE_MS) for r in trips)
    out, j = [], 0
    for a, b in zip(rows, rows[1:]):
        if a["t"] is None or b["t"] is None:
            continue
        while j < len(sends) and sends[j][0] < a["t"]:
            j += 1
        k = j
        while k < len(sends) and sends[k][0] < b["t"]:
            k += 1
        sel = sends[j:k]
        ul = 100.0 * sum(ok for _, ok in sel) / len(sel) if sel else None
        dn = [diff(a, b, f"cam_ul_{x}") for x in "ab"]
        ps = [diff(a, b, f"cam_psa_{x}") for x in "ab"]
        loss = 100.0 * (1 - sum(dn) / sum(ps)) if None not in dn + ps and sum(ps) > 0 else None
        out.append((a["t"], b["t"], ul, loss))
    return out


def both_ok(sec, ta, tb, inside=False):
    """inside: a second counts if it is fully in [ta, tb] (phases); else if its start is in [ta, tb) (whole run)"""
    cs = cam_start(rows)   # the first camera second is partial (packets in flight at the start): left out
    v = [ul >= ROB_MIN and loss < CAM_MAX_LOSS for s, e, ul, loss in sec
         if ((ta <= s and e <= tb) if inside else (ta <= s < tb))
         and ul is not None and loss is not None and (cs is None or s >= cs)]
    return (100.0 * sum(v) / len(v) if v else None), len(v)


rows = counters()
tput, smb, loss, _ = cam(rows, t0, tend)
print(f"cam_tput_mbps={fmt(tput, 2)}")
print(f"cam_sent_mbps={fmt(smb, 2)}")
print(f"cam_core_loss_pct={fmt(loss, 2)}")
mv = moves()
print(f"moves_rob={mv.get('rob', 0)}")
print(f"moves_cam={mv.get('cam', 0)}")

limits = [0.0]
try:
    for ln in open(f"{run}/timeline.log"):
        m = re.match(r"\s*t=([0-9.]+) ", ln)
        if m:
            limits.append(float(m[1]))
except OSError:
    pass
limits = sorted(set(x for x in limits if x < tend - t0)) + [tend - t0]
try:
    trips = json.load(open(f"{run}/robot-irtt.json"))["round_trips"]
except (OSError, ValueError, KeyError):
    trips = []
sec = per_second(rows, trips)
bo, bn = both_ok(sec, t0, tend)
print(f"both_ok_pct={fmt(bo)}")
print(f"both_ok_n={bn}")
for a, b in zip(limits, limits[1:]):
    ta, tb = t0 + a, t0 + b
    ul, dl = robot(trips, ta, tb) if trips else (None, None)
    ct, _, cl, cb = cam(rows, ta, tb)
    rb = rob_on_b(rows, ta, tb)
    pb, _ = both_ok(sec, ta, tb, inside=True)
    print(f"phase {a:g}-{b:g} s: both_ok_pct={fmt(pb)} rob_ul_in10={fmt(ul)} rob_dl_in10={fmt(dl)} rob_on_b={fmt(rb, 2)} "
          f"cam_tput_mbps={fmt(ct, 2)} cam_core_loss_pct={fmt(cl, 2)} cam_on_b={fmt(cb, 2)}")
