#!/usr/bin/env python3
"""Reads and checks a joint timeline (Joint/exp/scenarios/<name>.txt): RAN and core events on one clock.

Usage: timeline.py <file> [start rate of PSA-B in Mbit/s | off]
Output for the runner, one line per item:
  init|<hub command>;<hub command>...          path loss at the lab start
  end|<s>
  step|<s>|<core steps, ";" between>|<hub commands, ";" between>     one line per time, in time order
Exit code 1 and the reason on stderr if the file has an error.

Steps ("<time s> <step>"; "#" starts a comment):
  loss <ue1|ue2> <du1|du2> <dB>      path loss (hub control port, tools/rfsim-hub/rfsim-hub.cpp)
  noise <du1|du2|ue1|ue2> <dBFS>     noise at a receiver (lab start: -75, tools/lab-up.sh)
  n9 [a|b] <ms>                      N9 delay I-UPF <-> PSA-A (default) or PSA-B (Core/exp/lib/n9delay.sh)
  n9 <a|b> cut                       no user packets and no echo on N9 of this PSA; "n9 <a|b> <ms>" ends it
  rate <a|b> <Mbit/s|off>            rate limit of an exit (Core/exp/lib/rate.sh)
  fault <a|b> <on|off>               100 % loss of an exit (Core/exp/lib/fault.sh)
  cam-load <Mbit/s|off>              second upload of UE1
  end                                end of the timeline (required)
  init loss <ue> <du> <dB>           (line without a time) path loss at the lab start
No step before CAL_S: the core controller measures its reference in the first 20 s (check V14)."""
import re
import sys

CAL_S = 20
NUM = r"\d+(?:\.\d+)?"
HUB = (rf"loss ue[12] du[12] {NUM}", rf"noise (?:du|ue)[12] -{NUM}")
CORE = (r"n9 (?:(?:[ab] )?\d+|[ab] cut)", rf"rate [ab] (?:{NUM}|off)", r"fault [ab] (?:on|off)", rf"cam-load (?:{NUM}|off)")
INIT_DEFAULT = ["loss ue1 du2 10", "loss ue2 du1 10"]


class TimelineError(ValueError):
    pass


def side(step):
    """"ran" for a hub command, "core" for a core step, None for an unknown step."""
    if any(re.fullmatch(p, step) for p in HUB):
        return "ran"
    return "core" if any(re.fullmatch(p, step) for p in CORE) else None


def parse(text, rate_b="off"):
    """Returns (init commands, end in s, [(time, [core steps], [hub commands])])."""
    init, end, steps = [], None, {}
    for n, line in enumerate(text.splitlines(), 1):
        line = " ".join(line.split("#", 1)[0].split())
        if not line:
            continue
        head, _, rest = line.partition(" ")
        if head == "init":
            if not re.fullmatch(HUB[0], rest):
                raise TimelineError(f"line {n}: init needs 'loss <ue> <du> <dB>': {line}")
            init.append(rest)
        elif not re.fullmatch(NUM, head):
            raise TimelineError(f"line {n}: no time: {line}")
        elif rest == "end":
            if end is not None:
                raise TimelineError(f"line {n}: second end line")
            if not head.isdigit():
                raise TimelineError(f"line {n}: end in whole seconds: {line}")
            end = float(head)
        else:
            s = side(rest)
            if s is None:
                raise TimelineError(f"line {n}: unknown step: {line}")
            if float(head) < CAL_S:
                raise TimelineError(f"line {n}: step before {CAL_S} s (calibration of the core controller): {line}")
            steps.setdefault(float(head), {"core": [], "ran": []})[s].append(rest)
    if end is None or end < CAL_S + 10:
        raise TimelineError(f"no line '<s> end' with s >= {CAL_S + 10}")
    late = [t for t in steps if t >= end]
    if late:
        raise TimelineError(f"step at or after the end: {late[0]:g} s")
    # a fault and a rate limit use the same root qdisc (Core/exp/lib/rate.sh)
    words = [s.split() for v in steps.values() for s in v["core"]]
    limited = {w[1] for w in words if w[0] == "rate"} | ({"b"} if rate_b != "off" else set())
    both = limited & {w[1] for w in words if w[0] == "fault"}
    if both:
        raise TimelineError(f"fault and rate limit on the same exit ({', '.join(sorted(both))}): "
                            "for exit b start the runner with RATE_B_MBIT=off")
    return init or list(INIT_DEFAULT), end, [(t, v["core"], v["ran"]) for t, v in sorted(steps.items())]


def main():
    try:
        with open(sys.argv[1]) as f:
            init, end, steps = parse(f.read(), sys.argv[2] if len(sys.argv) > 2 else "off")
    except (OSError, TimelineError) as e:
        print(f"{sys.argv[1]}: {e}", file=sys.stderr)
        return 1
    print("init|" + ";".join(init))
    print(f"end|{end:g}")
    for t, core, ran in steps:
        print(f"step|{t:g}|{';'.join(core)}|{';'.join(ran)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
