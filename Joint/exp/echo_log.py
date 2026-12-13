#!/usr/bin/env python3
"""Core delay of both exits without the radio, once per second: GTP-U echo (note section 3.2, pilot P3).
Usage (in the namespace of the I-UPF): echo_log.py <csv> <I-UPF address> <exit>=<PSA address> ...
Runs until it is stopped. Each row is written at once, so that the joint controller can read the file later.
Columns: Joint/exp/DATA.md."""
import os
import signal
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pilots"))
import gtpu_echo  # noqa: E402

TIMEOUT_S = 0.8   # below the period of 1 s; a later response counts as lost


def main():
    path, src = sys.argv[1], sys.argv[2]
    peers = dict(x.split("=", 1) for x in sys.argv[3:])
    stop = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.append(1))
    start = time.time()
    k = 0
    with open(path, "w") as f:
        f.write("t,exit,rtt_ms\n")
        while not stop:
            for t, x, _, rtt in gtpu_echo.measure(src, peers, 0.01, 0.01, TIMEOUT_S):   # one echo to each exit
                f.write(f"{t:.6f},{x},{'' if rtt is None else f'{rtt:.3f}'}\n")
            f.flush()
            k += 1
            while not stop and time.time() < start + k:
                time.sleep(min(0.1, max(0.0, start + k - time.time())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
