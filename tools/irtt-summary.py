#!/usr/bin/env python3
"""irtt-summary.py - one-way delay percentiles and deadline share from an irtt JSON file.

Usage: tools/irtt-summary.py <irtt.json> [deadline_ms]   (default deadline 9 ms = RAN part of 5QI 82)
The script reads round_trips[].delay.send (UL) and .receive (DL), in ns.
Lost packets count as deadline misses (TS 23.501 5.7.3.4, delay-critical GBR).
"""

import json
import sys


def pct(values, q):
    """Return the q quantile (0..1) of a sorted list."""
    return values[min(len(values) - 1, int(q * len(values)))]


def main():
    path = sys.argv[1]
    deadline = float(sys.argv[2]) if len(sys.argv) > 2 else 9.0
    with open(path) as f:
        trips = json.load(f)["round_trips"]
    total = len(trips)
    for key, name in (("send", "UL"), ("receive", "DL")):
        ms = sorted(t["delay"][key] / 1e6 for t in trips if key in t.get("delay", {}))
        if not ms:
            print(f"{name}: no values")
            continue
        met = sum(v <= deadline for v in ms)
        print(
            f"{name}: n={len(ms)}/{total} p50={pct(ms, 0.5):.1f} p90={pct(ms, 0.9):.1f} "
            f"p99={pct(ms, 0.99):.1f} max={ms[-1]:.1f} ms; within {deadline:g} ms: {met / total * 100:.1f} %"
        )


if __name__ == "__main__":
    main()
