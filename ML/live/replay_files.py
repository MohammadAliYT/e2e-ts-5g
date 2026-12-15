#!/usr/bin/env python3
"""Test of ML/live/shadow.py without the lab: write the files of a recorded run again, line by line, in real time, as
the runner and its programs wrote them. Python 3 standard library only.

  replay_files.py <recorded run dir> <new dir>

All times move by a whole number of seconds (shift, saved in <new dir>/replay.json), so a second of the copy is the
same second of the record. Times of the lines:
  settings.txt         at once without t0 and tend; t0 at t0; tend 2 s after tend (the runner writes it last)
  ran.csv, ran_state.csv   at t_unix + 0.1 s (the xApp writes the window after its end)
  echo.csv, queue.csv, counters.csv   at their time column
  robot-live.txt, probe-live.txt   one line per reply at its receive time (from robot-irtt.json, probe-irtt.json)
Only an approximation of the lab: the real write times can differ. The lab shadow run shows the real effect.
"""
import csv
import json
import math
import os
import sys
import time


def irtt_lines(path):
    try:
        trips = json.load(open(path))["round_trips"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for r in trips:
        d, rx = r.get("delay", {}), r["timestamps"]["client"].get("receive", {})
        if "rtt" not in d or "wall" not in rx:
            continue
        out.append((rx["wall"] / 1e9, f"seq={r['seqno']} rtt={d['rtt'] / 1e6:.2f}ms rd={d.get('receive', 0) / 1e6:.2f}ms "
                                       f"sd={d.get('send', 0) / 1e6:.2f}ms ipdv=n/a\n"))
    return out


def csv_lines(path, tcol, delay=0.0, sep=","):
    try:
        lines = open(path).read().splitlines(keepends=True)
    except OSError:
        return None, []
    head = [ln for ln in lines if ln.startswith("#")]
    body = [ln for ln in lines if not ln.startswith("#")]
    if not body:
        return "".join(head), []
    cols = body[0].strip().split(sep) if sep == " " else next(csv.reader([body[0]]))
    i = cols.index(tcol)
    out = []
    for ln in body[1:]:
        v = ln.strip().split() if sep == " " else next(csv.reader([ln]))
        try:
            out.append((float(v[i]) + delay, ln))
        except (ValueError, IndexError):
            continue
    return "".join(head) + body[0], out


def main():
    src, dst = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")
    os.makedirs(dst, exist_ok=True)
    sett = dict(ln.rstrip("\n").split("=", 1) for ln in open(os.path.join(src, "settings.txt")) if "=" in ln)
    t0, tend = float(sett["t0"]), float(sett["tend"])
    start = t0 - 5
    shift = math.ceil(time.time() + 2 - start)
    json.dump({"src": os.path.abspath(src), "shift_s": shift}, open(os.path.join(dst, "replay.json"), "w"))
    ev = []                                     # (time in the record, file, text)
    with open(os.path.join(dst, "settings.txt"), "w") as f:
        f.writelines(f"{k}={v}\n" for k, v in sett.items() if k not in ("t0", "tend"))
    ev.append((t0, "settings.txt", f"t0={t0 + shift:.3f}\n"))
    ev.append((tend + 2, "settings.txt", f"tend={tend + shift:.3f}\n"))
    for name, tcol, delay, sep in (("ran.csv", "t_unix", 0.1, ","), ("ran_state.csv", "t_unix", 0.1, ","),
                                   ("echo.csv", "t", 0.0, ","), ("queue.csv", "t", 0.0, ","), ("counters.csv", "t", 0.0, " ")):
        head, rows = csv_lines(os.path.join(src, name), tcol, delay, sep)
        if head is None:
            continue
        with open(os.path.join(dst, name), "w") as f:
            f.write(head)
        ev += [(t, name, _shift_line(ln, name, tcol, shift, sep)) for t, ln in rows]
    for js, live in (("robot-irtt.json", "robot-live.txt"), ("probe-irtt.json", "probe-live.txt")):
        open(os.path.join(dst, live), "w").close()
        ev += [(t, live, ln) for t, ln in irtt_lines(os.path.join(src, js))]
    ev.sort(key=lambda e: e[0])
    files = {}
    print(f"replay {src} -> {dst}: {len(ev)} lines, shift {shift} s, end about {tend + 2 + shift:.0f}", flush=True)
    for t, name, text in ev:
        wait = t + shift - time.time()
        if wait > 0:
            time.sleep(wait)
        if name not in files:
            files[name] = open(os.path.join(dst, name), "a")
        files[name].write(text)
        files[name].flush()
    for f in files.values():
        f.close()
    print("replay: end", flush=True)


def _shift_line(ln, name, tcol, shift, sep):
    """The same line with its time columns moved by shift (t_unix stays an integer)."""
    if sep == " ":
        v = ln.rstrip("\n").split()
        v[0] = f"{float(v[0]) + shift:.3f}"
        return " ".join(v) + "\n"
    v = next(csv.reader([ln]))
    if name in ("ran.csv", "ran_state.csv"):
        v[0] = str(int(float(v[0])) + shift)
    else:
        v[0] = f"{float(v[0]) + shift:.6f}"
    return ",".join(v) + "\n"


if __name__ == "__main__":
    sys.exit(main())
