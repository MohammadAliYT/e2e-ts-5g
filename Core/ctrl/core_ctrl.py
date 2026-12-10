#!/usr/bin/env python3
"""Core traffic steering controller (phase 5, Stage 5): an AF that moves the robot or camera flow between PSA-A
(central) and PSA-B (edge) with Nnef_TrafficInfluence requests.

Design: notes/adr/ADR-001-core-only-controller.md (decided by Ali on 8 Dec: inputs measured by the controller itself,
Python 3 standard library, placement in Core/ctrl/, started by Core/exp/core-run.sh in mode ctrl, checked by V9).

Modules (one job each; the same split as the RAN controller Controller/xapp/e2e_ctrl):
  config.py        configuration from the environment variables below
  inputs.py        read the irtt live output and the counters (RAN: collect/)
  state.py         packet history, reference (calibration), exit of each flow (RAN: state/)
  snapshot.py      what the policy sees in one window; common format for a later joint controller
  decide/          rules.py (robot: C1, C3, C4; camera: C2, trial return), stability.py (hold, block, block
                   time per exit), __init__.py (order of the flows and of the moves)
  act.py           TI requests to the NEF and the confirmation of each move (RAN: act/)
  decision_log.py  one row per flow and window (RAN: decide/decision_log.c)
Loop (this file; RAN: loop/tick.c): once per window (default 1 s): read the inputs, update the state, check the
pending moves, make the snapshot, decide, send the TI request or DELETE of each MOVE or RETURN, write the rows.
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
  E2E_POLICY           rules (default) | stay (no action, for a control run)
  E2E_DELAY_RULE       min (default) | share: the C1 and C4 rules (decide/rules.py; share = the rules before 8 Dec)
  E2E_T0               start time of the timeline (epoch s; default: start of the controller): the calibration
                       runs from E2E_T0 to E2E_T0 + E2E_CAL_S
  Rule values (decide/rules.py; start values: proposal of 8 Dec):
  E2E_C1_LOW_PCT=50    C1: worst robot share within the deadline below this value ...
  E2E_C1_WINDOWS=3     ... in this number of windows in a row: MOVE to PSA-B
  E2E_C4_HIGH_PCT=70   C4: worst probe share (PSA-A) within the deadline at or above this value ...
  E2E_C4_PROBE_S=5     ... over a sliding window of this length ...
  E2E_C4_DWELL_S=10    ... for this time: RETURN to PSA-A
  E2E_HOLD_S=10        no new move of a flow for this time after its last move
  E2E_CONFIRM_S=3      a move must show on the counters within this time, else it failed
  E2E_FAIL_BLOCK_S=30  PSA-B is not a target for this time after a failed move
  E2E_PROBE_INTERVAL_S=0.02 probe send interval (Core/exp/lib/measure.sh m_probe, PROBE_MS; 0.1 before 9 Dec)
  E2E_C3_MIN_PCT=50    C3: fewer robot replies than this share of the expected number (window / robot interval) ...
  E2E_C3_WINDOWS=2     ... in this number of windows in a row: the exit has a fault
  E2E_ROB_INTERVAL_S=0.01  robot send interval (Core/exp/lib/measure.sh m_robot)
  Minimum rules (E2E_DELAY_RULE=min; decided by Ali on 8 Dec, notes/phase5-stage5-core-ctrl.md section 8):
  E2E_CAL_S=20         calibration time: reference = fastest UL and DL one-way delay of robot and probe
  E2E_MIN_DL_MS=1      C1/C4: DL minimum above (C1) or at most (C4) reference + this value
  E2E_MIN_UL_MS=3      C1/C4: UL minimum above (C1) or at most (C4) reference + this value
  E2E_MIN_UL_WIN_S=5   C1: the robot UL minimum is taken over this sliding window (C4: E2E_C4_PROBE_S)
  Two flows (notes/phase5-stage5-two-flow.md; start values of 9 Dec):
  E2E_ROB_5QI=82, E2E_CAM_5QI=4   5QI of each flow: its default priority level sets the order (config.py)
  E2E_C2_WIN_S=3       C2: delivered share of the camera on its exit (DN / into the PSA) over this sliding window ...
  E2E_C2_MIN_PCT=95    ... below this value ...
  E2E_C2_WINDOWS=2     ... in this number of decisions in a row: the exit is full
  E2E_C2_MIN_PKTS=100  C2: no value with fewer camera packets into the PSA in the window
  E2E_C2_BLOCK_S=60    a full exit is not a camera target for this time (start value of its block time)
  E2E_C2_BLOCK_MAX_S=480  largest block time of an exit (it doubles after a failed arrival)
  E2E_C2_TRIAL_S=10    a full mark of an exit within this time after the camera arrived on it (C2 move or trial
                       return): the arrival failed; also the time a robot C1 move waits after a camera arrival on
                       the robot's exit (decide/__init__.py item 6)
At the end of the calibration the controller writes one line to its output (input of check V14,
Core/exp/lib/v14_cal.py):
  core_ctrl: calibration rob_seq=<lo>-<hi> rob_ul=<ms> rob_dl=<ms> prb_seq=<lo>-<hi> prb_ul=<ms> prb_dl=<ms>
"""
import os
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import act            # noqa: E402
import config         # noqa: E402
import decide         # noqa: E402
import decision_log   # noqa: E402
import inputs         # noqa: E402
import snapshot       # noqa: E402
import state          # noqa: E402


def main():
    cfg, flows = config.load()
    run = config.env("E2E_RUN_DIR")
    rob = inputs.IrttTail(os.path.join(run, "robot-live.txt"))
    prb = inputs.IrttTail(os.path.join(run, "probe-live.txt"))
    cnt = inputs.Counters(os.path.join(run, "counters.csv"))
    nef = act.Nef(cfg["nef_url"], os.path.join(run, "ctrl-ti.log"), flows)
    open(nef.ti_log, "a").close()
    log = decision_log.DecisionLog(os.path.join(run, "decisions.csv"), cfg)
    mem = {f: decide.new_mem(f) for f in cfg["flows"]}
    stab = {f: decide.FlowStab(cfg) for f in cfg["flows"]}

    stop = {"sig": None}

    def on_signal(signum, _frame):
        stop["sig"] = signum
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    t_start = time.time()
    cfg["t0"] = float(os.environ.get("E2E_T0") or t_start)
    cal_end = cfg["t0"] + cfg["cal_s"]
    st = state.State(cfg["flows"], cal_end, cfg["window_s"])
    print(f"core_ctrl: start {t_start:.3f}, {cfg['duration_s']:.0f} s, window {cfg['window_s']} s, "
          f"policy {cfg['policy']}, delay rule {cfg['delay_rule']}, calibration until {cal_end:.3f}", flush=True)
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
        # inputs, state
        stats = {}
        for name, src in (("rob", rob), ("prb", prb)):
            stats[name], rec = src.read(cfg["deadline_ms"], t)
            st.hist[name].add(rec, t)
        c = cnt.read(cfg["window_s"])
        st.cnt.add(t, c)
        st.ref.update(t, stats)
        # pending moves (confirmation), then the snapshot
        flow_dir = {"rob": "ul", "cam": cfg["cam_dir"]}
        pending = {}
        for f in cfg["flows"]:
            pending[f] = nef.check_pending(f, c.get(f"{f}_{flow_dir[f]}_a"), c.get(f"{f}_{flow_dir[f]}_b"), t,
                                           cfg["confirm_s"])
            stab[f].note_confirmation(pending[f], t, cfg)
        snap = snapshot.build(t, cfg, stats, c, st, stab, pending)
        # decide, act, log
        for d in decide.run(snap, mem, cfg):
            f = d["flow"]
            stab[f].apply(d, t, cfg)
            c2_streak = getattr(mem[f], "c2_streak", None)   # logged as decided (before the reset of a move)
            result = ""
            if d["action"] in ("MOVE", "RETURN"):
                ok = nef.move(f, t) if d["action"] == "MOVE" else nef.ret(f, t)
                result = "ok" if ok else "fail"
                stab[f].note_result(d["action"], ok, d["rule"], t, cfg, d.get("trial", False))
                if ok:
                    st.serving[f] = "b" if d["action"] == "MOVE" else "a"
                mem[f].reset()
            log.row(decision_log.row_values(snap, d, mem[f], nef.sub.get(f, ""), result, c2_streak))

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
