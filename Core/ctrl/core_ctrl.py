#!/usr/bin/env python3
"""Core traffic steering controller (phase 5, Stage 5): an AF that moves the robot or camera flow between PSA-A
(central) and PSA-B (edge) with Nnef_TrafficInfluence requests.

Design: notes/adr/ADR-001-core-only-controller.md (decided by Ali on 8 Dec: inputs measured by the controller itself,
Python 3 standard library, placement in Core/ctrl/, started by Core/exp/core-run.sh in mode ctrl, checked by V9).

Loop: once per window (default 1 s): read the inputs (inputs.py), make the snapshot, run the policy (policy.py),
send the TI request or DELETE of each MOVE or RETURN (act.py), write one decision log row per flow (dlog.py).
Stop: after E2E_CTRL_DURATION_S (exit code 0), or at SIGTERM or SIGINT (exit code 2). At the stop the controller
deletes each open TI subscription (the NEF keeps them in memory only).

Environment (Core/exp/core-run.sh sets them):
  E2E_RUN_DIR          run folder: reads robot-live.txt, probe-live.txt, counters.csv; writes decisions.csv and
                       ctrl-ti.log (required)
  E2E_CTRL_DURATION_S  run time in s (required)
  E2E_WINDOW_S         decision interval in s (default 1)
  E2E_DEADLINE_MS      one-way delay deadline of the robot flow (default 10, PDB of 5QI 82, ADR section 2.7)
  E2E_CAM_DIR          camera direction ul | dl (default ul): the counter direction of the camera flow
  E2E_NEF_URL          TI subscription collection of the AF
  E2E_DNN, E2E_SNSSAI  DNN and S-NSSAI (8 hex digits SST+SD) of the TI request
  E2E_ROB_GPSI, E2E_ROB_DESC, E2E_CAM_GPSI, E2E_CAM_DESC   GPSI and flow description per flow (lib/common.sh)
"""
import os
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import act      # noqa: E402
import dlog     # noqa: E402
import inputs   # noqa: E402
import policy   # noqa: E402

FLOWS = ("rob", "cam")


class FlowState:
    """Per-flow state: open TI subscription, time and kind of the last move. The stability values of rule
    set C1-C4 (dwell time, failed targets) use it in the next steps."""
    def __init__(self):
        self.last_move_t = None
        self.last_action = ""


def env(name, default=None):
    v = os.environ.get(name, default)
    if v is None:
        sys.exit(f"core_ctrl: environment variable {name} is not set")
    return v


def exit_seen(a, b):
    """Exit of a flow in this window from its packet counts: a, b, ab (both), - (no packets), "" (unknown)."""
    if a is None or b is None:
        return ""
    if a > 0 and b > 0:
        return "ab"
    return "a" if a > 0 else ("b" if b > 0 else "-")


def main():
    run = env("E2E_RUN_DIR")
    snssai = env("E2E_SNSSAI", "01010203")
    cfg = {
        "duration_s": float(env("E2E_CTRL_DURATION_S")),
        "window_s": float(env("E2E_WINDOW_S", "1")),
        "deadline_ms": float(env("E2E_DEADLINE_MS", "10")),
        "cam_dir": env("E2E_CAM_DIR", "ul"),
        "nef_url": env("E2E_NEF_URL", "http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions"),
        "policy": "skeleton (STAY only)",
        "flows": FLOWS,
    }
    flows = {f: {"gpsi": env(f"E2E_{f.upper()}_GPSI"), "desc": env(f"E2E_{f.upper()}_DESC"),
                 "dnn": env("E2E_DNN", "internet"), "sst": int(snssai[:2], 16), "sd": snssai[2:].lower()}
             for f in FLOWS}
    for f in FLOWS:
        cfg[f"{f}_gpsi"], cfg[f"{f}_desc"] = flows[f]["gpsi"], flows[f]["desc"]
    flow_dir = {"rob": "ul", "cam": cfg["cam_dir"]}

    rob = inputs.IrttTail(os.path.join(run, "robot-live.txt"))
    prb = inputs.IrttTail(os.path.join(run, "probe-live.txt"))
    cnt = inputs.Counters(os.path.join(run, "counters.csv"))
    nef = act.Nef(cfg["nef_url"], os.path.join(run, "ctrl-ti.log"), flows)
    open(nef.ti_log, "a").close()
    log = dlog.DecisionLog(os.path.join(run, "decisions.csv"), cfg)
    state = {f: FlowState() for f in FLOWS}

    stop = {"sig": None}

    def on_signal(signum, _frame):
        stop["sig"] = signum
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    t_start = time.time()
    print(f"core_ctrl: start {t_start:.3f}, {cfg['duration_s']:.0f} s, window {cfg['window_s']} s, "
          f"policy {cfg['policy']}", flush=True)
    k = 0
    while stop["sig"] is None:
        k += 1
        t_next = t_start + k * cfg["window_s"]
        if t_next > t_start + cfg["duration_s"]:
            break
        while stop["sig"] is None and time.time() < t_next:
            time.sleep(min(0.1, max(0.0, t_next - time.time())))
        if stop["sig"] is not None:
            break
        t = time.time()
        snap = {"t": t, "rob": rob.read(cfg["deadline_ms"]), "prb": prb.read(cfg["deadline_ms"]), "cnt": cnt.read(cfg["window_s"])}
        for d in policy.decide(snap, state, cfg):
            f = d["flow"]
            result = ""
            if d["action"] == "MOVE":
                result = "ok" if nef.post(f) else "fail"
            elif d["action"] == "RETURN":
                result = "ok" if nef.delete(f) else "fail"
            if result == "ok":
                state[f].last_move_t, state[f].last_action = t, d["action"]
            a = snap["cnt"].get(f"{f}_{flow_dir[f]}_a")
            b = snap["cnt"].get(f"{f}_{flow_dir[f]}_b")
            r, p = snap["rob"], snap["prb"]
            log.row({"t": f"{t:.3f}", "flow": f, "exit_seen": exit_seen(a, b), "pkts_a": a, "pkts_b": b,
                     "ti_sub": nef.sub.get(f, ""),
                     "rob_n": r["n"], "rob_lost": r["lost"], "rob_ul_p50": r["ul_p50"], "rob_ul_p90": r["ul_p90"],
                     "rob_ul_in": r["ul_in"], "rob_dl_p50": r["dl_p50"], "rob_dl_p90": r["dl_p90"],
                     "rob_dl_in": r["dl_in"],
                     "prb_n": p["n"], "prb_lost": p["lost"], "prb_ul_p90": p["ul_p90"], "prb_dl_p90": p["dl_p90"],
                     "prb_ul_in": p["ul_in"], "prb_dl_in": p["dl_in"],
                     "rule": d["rule"], "action": d["action"], "target": d["target"], "result": result,
                     "reason": d["reason"]})

    nef.delete_all()
    log.close()
    if stop["sig"] is not None:
        print(f"core_ctrl: stopped by signal {stop['sig']} after {time.time() - t_start:.1f} s, {k - 1} windows",
              flush=True)
        return 2
    print(f"core_ctrl: end after {time.time() - t_start:.1f} s, {k - 1} windows", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
