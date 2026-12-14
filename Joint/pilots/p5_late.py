#!/usr/bin/env python3
"""Pilot P5 (p5-late-report.sh): a handover at the moment of a measurement report, and what the CU does with its numbers.

  p5_late.py drive <ue2.log> <cu.out> <folder of nrMAC_stats> <command pipe> <tries.csv> <max s> <n>
      UE2 sends a report each 1.030 or 1.056 s (joint runs, 36092 reports). The xApp sends its command at the full second
      (Controller/xapp/e2e_ctrl/loop/tick.c). drive waits until the next report is expected near a full second and then asks for a
      handover of UE2 to the other DU. Ends after <n> handovers with a lost message, after <max s>, or 45 s after a handover that the
      CU did not complete.
  p5_late.py eval-fix <cu.out> <n>    test of oai-cu-srb1-reorder-limit.patch: "P5 PASS" if <n> handovers had a lost message, and the
      CU completed each handover of UE2 and keeps no message. Lost: dropped by the CU, or never arrived (the CU saw a gap).
  p5_late.py eval <cu.out>      prints "P5 PASS|FAIL <detail>"; PASS = the hypothesis is confirmed. Exit code 1 if not.

Hypothesis: the CU drops a late message of SRB1 and then waits for its number for ever, so it keeps all later messages (also
"handover complete"). The numbers come from oai-cu-srb1-sn-log.patch."""
import csv
import os
import re
import sys
import time

UE = 2
STEPS = (1.030, 1.056)             # s between two reports
WINDOW = (-0.010, 0.004)           # report time after the full second: the 3 faults of 13 and 14 Dec
PAUSE_S = 12                       # between two tries: cooldown of the xApp 5 s, confirmation up to 10 s
LEAD_S = 0.3                       # the command is in the pipe this long before the full second
AFTER_S = 45                       # the old DU releases the UE after about 36 s
DROP = "unexpected DU UE ID"
ACK = rf"HO acknowledged: Send reconfiguration for UE {UE}/"
COMPLETE = rf"UE ID {UE} RNTI \w+\) Received RRCReconfigurationComplete"
SN = rf"\[e2e-ts srb1-sn\] UE {UE} received number (\d+), expected (\d+), next to deliver (\d+), waiting (\d+)"


def target_second(last):
    """Full second at which the report after <last> is expected in WINDOW, else None."""
    for step in STEPS:
        t = last + step
        if WINDOW[0] <= t - round(t) <= WINDOW[1]:
            return round(t)
    return None


def reports(text):
    return [float(x) for x in re.findall(r"(\d{10}\.\d+) \[NR_RRC\] MeasurementReport Encoded", text)]


def serving(stats):
    """1 or 2; None if UE2 is in-sync on no DU or on both."""
    on = []
    for d in (1, 2):
        try:
            with open(os.path.join(stats, f"du{d}", "nrMAC_stats.log"), errors="replace") as f:
                if f"CU-UE-ID {UE} in-sync" in f.read():
                    on.append(d)
        except OSError:
            pass
    return on[0] if len(on) == 1 else None


def gap(text):
    """True if the CU kept a message of UE2 because an earlier number is missing."""
    return any(int(m[3]) > 0 for m in re.findall(SN, text))


class Tail:
    def __init__(self, path):
        self.f, self.rest = open(path, errors="replace"), ""
        self.f.seek(0, os.SEEK_END)

    def read(self):
        """New complete lines."""
        lines, _, self.rest = (self.rest + self.f.read()).rpartition("\n")
        return lines


def drive(ue_log, cu_out, stats, pipe, out, max_s, want):
    ue, cu, t_end = Tail(ue_log), Tail(cu_out), time.time() + max_s
    rep, last_try, n, n_lost = [], 0.0, 0, 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_command", "target_du", "last_report_ms", "lost", "complete"])   # last_report_ms: after the full second, at most 100 ms away
        while time.time() < t_end:
            time.sleep(0.02)
            rep = (rep + reports(ue.read()))[-50:]
            now = time.time()
            if not rep or now - last_try < PAUSE_S or now - rep[-1] > 1.0:
                continue
            t = target_second(rep[-1])
            if t is None or t - now < LEAD_S:
                continue
            time.sleep(t - LEAD_S - now)
            du = serving(stats)
            if du is None:
                continue
            cu.read()
            with open(pipe, "w") as p:
                p.write(f"ho {UE} {3 - du}\n")
            last_try, n = t, n + 1
            time.sleep(t + 2 - time.time())
            rep = (rep + reports(ue.read()))[-50:]
            near = [x - t for x in rep if abs(x - t) <= 0.1]
            new = cu.read()
            lost = "dropped by the CU" if DROP in new else "before the CU" if gap(new) else "no"
            done = bool(re.search(COMPLETE, new))
            sent = bool(re.search(ACK, new))
            n_lost += lost != "no"
            state = "complete" if done else "NOT complete" if sent else "not sent"
            w.writerow([t, 3 - du, " ".join(f"{1000 * x:.1f}" for x in near) or "-", lost, state])
            f.flush()
            print(f"  try {n}: UE2 to DU{3 - du}, report at {', '.join(f'{1000 * x:+.1f}' for x in near) or 'another time'} ms, "
                  f"lost message: {lost}, handover {state}", flush=True)
            if sent and not done:
                time.sleep(AFTER_S)
                return 0
            if n_lost >= want:
                time.sleep(5)      # the messages after the last handover
                return 0
    return 0


def evaluate(text):
    """(passed, detail) for the first dropped message of UE2."""
    drop, recv, complete, ho = [], [], False, 0
    for ln in text.splitlines():
        if re.search(ACK, ln):
            if drop:
                break                  # a later handover: not part of this case
            ho += 1
        elif m := re.search(rf"\[e2e-ts srb1-sn\] UE {UE} dropped number (\d+)", ln):
            drop.append(int(m[1]))
        elif m := re.search(SN, ln):
            if drop:
                recv.append(tuple(map(int, m.groups())))
        elif drop and re.search(COMPLETE, ln):
            complete = True
    if not drop:
        return False, f"no decision: no late message of UE{UE} in {ho} handovers"
    txt = f"handover {ho}: the CU dropped number {', '.join(map(str, drop))}"
    if not recv:
        return False, f"{txt}, then no message on SRB1: lost before the CU, another cause"
    stuck = [r for r in recv if r[3] > 0 and r[2] % 4096 == drop[0]]
    got = f"then {len(recv)} messages ({recv[0][0]} to {recv[-1][0]}), {len(stuck)} of them kept, next to deliver {recv[-1][2]}"
    if complete:
        return False, f"{txt}, {got}, but \"handover complete\" arrived: no fault in this handover"
    if len(stuck) == len(recv):
        return True, f"{txt}, {got}, no \"handover complete\": the CU waits for the dropped number"
    return False, f"{txt}, {got}, no \"handover complete\": the messages were delivered, so the fault is after PDCP"


def evaluate_fix(text, want):
    """(passed, detail) over all handovers of UE2 with oai-cu-srb1-reorder-limit.patch."""
    hos = []      # per handover: dropped messages, a gap in the numbers, complete, messages that wait at the end of the handover
    for ln in text.splitlines():
        if re.search(ACK, ln):
            hos.append({"dropped": 0, "gap": False, "complete": False, "waiting": 0})
        elif not hos:
            continue
        elif re.search(rf"\[e2e-ts srb1-sn\] UE {UE} dropped number", ln):
            hos[-1]["dropped"] += 1
        elif m := re.search(SN, ln):
            hos[-1]["waiting"] = int(m[4])
            hos[-1]["gap"] |= int(m[4]) > 0
        elif re.search(COMPLETE, ln):
            hos[-1]["complete"] = True
    drop, before = sum(h["dropped"] > 0 for h in hos), sum(h["gap"] and not h["dropped"] for h in hos)
    txt = (f"{len(hos)} handovers of UE{UE}, {drop + before} with a lost message ({drop} dropped by the CU, {before} lost before the CU), "
           f"{sum(h['complete'] for h in hos)} complete")
    for i, h in enumerate(hos, 1):
        if not h["complete"] or h["waiting"]:
            return False, f"{txt}; handover {i}: {'complete' if h['complete'] else 'not complete'}, {h['waiting']} messages wait"
    if drop + before < want:
        return False, f"{txt}; no decision: want {want} handovers with a lost message"
    return True, f"{txt}, no message waits"


def main():
    if sys.argv[1] == "drive":
        return drive(*sys.argv[2:7], float(sys.argv[7]), int(sys.argv[8]))
    with open(sys.argv[2], errors="replace") as f:
        ok, txt = evaluate_fix(f.read(), int(sys.argv[3])) if sys.argv[1] == "eval-fix" else evaluate(f.read())
    print(f"P5 {'PASS' if ok else 'FAIL'} {txt}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
