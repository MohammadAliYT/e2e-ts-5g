#!/usr/bin/env python3
"""irtt-timeline.py - one-way delay distribution and delay over time from an irtt JSON file.
Usage: tools/irtt-timeline.py <irtt.json> [window_s] [deadline_ms]   (defaults: 10 s windows, 9 ms deadline)
Output:
  1. histogram of the UL (send) and DL (receive) one-way delay in 1 ms buckets;
  2. one line per time window: median and share above the deadline, UL and DL.
Use: check whether the UL delay has two levels (one TDD period apart) and whether they change over time.
Time of a packet = seqno x send interval (from the irtt config in the file, else 10 ms)."""

import json
import sys
from collections import Counter


def median(v):
    s = sorted(v)
    return s[len(s) // 2] if s else float("nan")


def main():
    path = sys.argv[1]
    window = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    deadline = float(sys.argv[3]) if len(sys.argv) > 3 else 9.0
    with open(path) as f:
        j = json.load(f)
    trips = j["round_trips"]
    interval_s = j.get("config", {}).get("interval", 10_000_000) / 1e9  # irtt stores ns
    rows = []
    for t in trips:
        d = t.get("delay", {})
        rows.append(
            (t["seqno"] * interval_s, d.get("send", None), d.get("receive", None))
        )

    for idx, name in ((1, "UL"), (2, "DL")):
        ms = [r[idx] / 1e6 for r in rows if r[idx] is not None]
        if not ms:
            print(f"{name}: no values")
            continue
        h = Counter(int(v) for v in ms)
        print(f"{name} one-way delay, {len(ms)} packets (bucket = [n, n+1) ms):")
        for b in sorted(h):
            bar = "#" * max(1, round(60 * h[b] / len(ms))) if h[b] else ""
            print(f"  {b:3d} ms {h[b]:6d} {100 * h[b] / len(ms):6.2f} % {bar}")

    print(
        f"\nper {window:g} s window: UL median / >{deadline:g} ms | DL median / >{deadline:g} ms"
    )
    end = max(r[0] for r in rows)
    w0 = 0.0
    while w0 <= end:
        part = [r for r in rows if w0 <= r[0] < w0 + window]
        ul = [r[1] / 1e6 for r in part if r[1] is not None]
        dl = [r[2] / 1e6 for r in part if r[2] is not None]
        if part:
            ul_late = (
                100 * sum(v > deadline for v in ul) / len(ul) if ul else float("nan")
            )
            dl_late = (
                100 * sum(v > deadline for v in dl) / len(dl) if dl else float("nan")
            )
            print(
                f"  {w0:5.0f}-{w0 + window:5.0f} s  UL {median(ul):5.1f} ms {ul_late:5.1f} %  |  DL {median(dl):5.1f} ms {dl_late:5.1f} %"
            )
        w0 += window


if __name__ == "__main__":
    main()
