"""KPI of each second: the answer for target A (early warning). Python 3 standard library only.

The same rule as both_ok_pct of Joint/exp/joint_eval.py kpis() (phase 6 note, section 5), but for each second:
  UE2 good: >= 50 % of its packets within 10 ms in UL and in DL (a lost packet is a miss)
  UE1 good: loss < 5 % from the UE to the DN, against the planned rate (base rate plus the extra upload while it is on)
A second = the interval between two rows of counters.csv (about 1 s). ML/test/test_kpi.py checks that the mean of
these seconds gives the both_ok_pct of results/joint/summary.csv.

The planned rate of UE1 comes from settings.txt and events.csv. This is allowed for a target. It is never an input.
"""
import math

from dataset.run import num

DEADLINE_MS, UE2_MIN_PCT, UE1_MAX_LOSS_PCT = 10.0, 50.0, 5.0
PKT_BITS = 1200 * 8          # iperf3 -l 1200 (tools/traffic.sh)
DN = ("cam_ul_a", "cam_ul_b")


def diff(a, b, cols):
    v = [None if a.get(c) is None or b.get(c) is None else b[c] - a[c] for c in cols]
    return None if None in v else sum(v)


def planned_packets(run, a, b):
    """Packets that UE1 should send from a to b (Joint/exp/joint_eval.py planned_packets)."""
    n = float(run.set["CAM_RATE_MBIT"]) * (b - a)
    ev = [(num(e["t_real"]), e["value"]) for e in run.events if e["type"] == "cam-load" and e["result"] == "ok"]
    for i, (t, v) in enumerate(ev):
        t2 = ev[i + 1][0] if i + 1 < len(ev) else run.tend
        if v != "off":
            n += float(v) * max(0.0, min(b, t2) - max(a, t))
    return n * 1e6 / PKT_BITS


def seconds(run):
    """One dict per second of the timeline: t_start, t_end (epoch s), sec (= ceil(t_end), the second in which the window
    ends), ue2_ul_pct, ue2_dl_pct, ue2_n, ue1_loss_pct, ue2_bad, ue1_bad, both_ok. Seconds without UE2 packets or
    without a counter value are left out, as in joint_eval."""
    pk = [p for p in run.rob if run.t0 <= p[0] <= run.tend]
    rows = [r for r in run.cnt if r.get("t") is not None and run.t0 <= r["t"] <= run.tend]
    # UE1 starts some 100 ms after t0 (iperf3): count from the first full second with its packets
    first = next((i + 1 for i, (a, b) in enumerate(zip(rows, rows[1:])) if (diff(a, b, DN) or 0) > 0), None)
    if first is None:
        return []
    out, j = [], 0
    for x, y in zip(rows[first:], rows[first + 1:]):
        while j < len(pk) and pk[j][0] < x["t"]:
            j += 1
        k = j
        while k < len(pk) and pk[k][0] < y["t"]:
            k += 1
        sel, got = pk[j:k], diff(x, y, DN)
        if not sel or got is None:
            continue
        ul = 100 * sum(p[1] <= DEADLINE_MS for p in sel) / len(sel)
        dl = 100 * sum(p[2] <= DEADLINE_MS for p in sel) / len(sel)
        loss = 100 * (1 - got / planned_packets(run, x["t"], y["t"]))
        ue2_bad = ul < UE2_MIN_PCT or dl < UE2_MIN_PCT
        ue1_bad = loss >= UE1_MAX_LOSS_PCT
        out.append({"t_start": x["t"], "t_end": y["t"], "sec": math.ceil(y["t"]), "ue2_ul_pct": ul, "ue2_dl_pct": dl,
                    "ue2_n": len(sel), "ue1_loss_pct": loss, "ue2_bad": ue2_bad, "ue1_bad": ue1_bad,
                    "both_ok": not ue2_bad and not ue1_bad})
    return out
