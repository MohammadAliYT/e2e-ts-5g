#!/usr/bin/env python3
"""Queue of both exits, once per second (note section 6.2 "Exit queue").
Usage: queue_log.py <csv> <exit>:<ul|dl>:<namespace>:<device> ...   (needs root; runs until it is stopped)
Source: "tc -s -j qdisc show", root qdisc of the N6 link ends. ul = PSA end, dl = DN end (Core/exp/lib/fault.sh
fault_ends). Columns: Joint/exp/DATA.md."""
import json
import signal
import subprocess
import sys
import time

HEADER = "t,exit,dir,qdisc,packets,drops,backlog_bytes,backlog_packets"


def root_row(text):
    """(kind, packets, drops, backlog bytes, backlog packets) of the root qdisc; None: no data.
    "noqueue" (no limit set) has no queue and no counters: the values stay empty, not 0."""
    try:
        for q in json.loads(text):
            if q.get("root"):
                if q["kind"] == "noqueue":
                    return "none", "", "", "", ""
                return q["kind"], q["packets"], q["drops"], q["backlog"], q["qlen"]
    except (ValueError, KeyError, TypeError):
        pass
    return None


def main():
    ends = [e.split(":") for e in sys.argv[2:]]
    stop = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.append(1))
    start = time.time()
    k = 0
    with open(sys.argv[1], "w") as f:
        f.write(HEADER + "\n")
        while not stop:
            for x, d, ns, dev in ends:
                t = time.time()
                r = subprocess.run(["ip", "netns", "exec", ns, "tc", "-s", "-j", "qdisc", "show", "dev", dev],
                                   capture_output=True, text=True)
                row = root_row(r.stdout)
                if row is not None:
                    f.write(f"{t:.3f},{x},{d}," + ",".join(str(v) for v in row) + "\n")
            f.flush()
            k += 1
            while not stop and time.time() < start + k:
                time.sleep(min(0.1, max(0.0, start + k - time.time())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
