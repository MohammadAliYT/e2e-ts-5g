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
  E2E_POLICY           rules (default) | stay (no action, for a control run)
  E2E_DELAY_RULE       min (default) | share: the C1 and C4 rules (policy.py; share = the rules before 8 Dec)
  E2E_T0               start time of the timeline (epoch s; default: start of the controller): the calibration
                       runs from E2E_T0 to E2E_T0 + E2E_CAL_S
  Rule values (policy.py; start values: proposal of 8 Dec):
  E2E_C1_LOW_PCT=50    C1: worst robot share within the deadline below this value ...
  E2E_C1_WINDOWS=3     ... in this number of windows in a row: MOVE to PSA-B
  E2E_C4_HIGH_PCT=70   C4: worst probe share (PSA-A) within the deadline at or above this value ...
  E2E_C4_PROBE_S=5     ... over a sliding window of this length ...
  E2E_C4_DWELL_S=10    ... for this time: RETURN to PSA-A
  E2E_HOLD_S=10        no new move of a flow for this time after its last move
  E2E_CONFIRM_S=3      a move must show on the counters within this time, else it failed
  E2E_FAIL_BLOCK_S=30  PSA-B is not a target for this time after a failed move
  E2E_PROBE_INTERVAL_S=0.1  probe send interval (Core/exp/lib/measure.sh m_probe)
  E2E_C3_MIN_PCT=50    C3: fewer robot replies than this share of the expected number (window / robot interval) ...
  E2E_C3_WINDOWS=2     ... in this number of windows in a row: the exit has a fault
  E2E_ROB_INTERVAL_S=0.01  robot send interval (Core/exp/lib/measure.sh m_robot)
  Minimum rules (E2E_DELAY_RULE=min; decided by Ali on 8 Dec, notes/phase5-stage5-core-ctrl.md section 8):
  E2E_CAL_S=20         calibration time: reference = fastest UL and DL one-way delay of robot and probe
  E2E_MIN_DL_MS=1      C1/C4: DL minimum above (C1) or at most (C4) reference + this value
  E2E_MIN_UL_MS=3      C1/C4: UL minimum above (C1) or at most (C4) reference + this value
  E2E_MIN_UL_WIN_S=5   C1: the robot UL minimum is taken over this sliding window (C4: E2E_C4_PROBE_S)
At the end of the calibration the controller writes one line to its output (input of check V14,
Core/exp/lib/v14_cal.py):
  core_ctrl: calibration rob_seq=<lo>-<hi> rob_ul=<ms> rob_dl=<ms> prb_seq=<lo>-<hi> prb_ul=<ms> prb_dl=<ms>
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


def env(name, default=None):
    v = os.environ.get(name, default)
    if v is None:
        sys.exit(f"core_ctrl: environment variable {name} is not set")
    return v


def _v(x):
    return "-" if x is None else f"{x:.3f}"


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
        "policy": env("E2E_POLICY", "rules"),
        "delay_rule": env("E2E_DELAY_RULE", "min"),
        "flows": FLOWS,
    }
    for k, d in (("c1_low_pct", "50"), ("c1_windows", "3"), ("c4_high_pct", "70"), ("c4_probe_s", "5"),
                 ("c4_dwell_s", "10"), ("hold_s", "10"), ("confirm_s", "3"), ("fail_block_s", "30"),
                 ("probe_interval_s", "0.1"), ("c3_min_pct", "50"), ("c3_windows", "2"), ("rob_interval_s", "0.01"),
                 ("cal_s", "20"), ("min_dl_ms", "1"), ("min_ul_ms", "3"), ("min_ul_win_s", "5")):
        cfg[k] = float(env("E2E_" + k.upper(), d))
    cfg["c1_windows"] = int(cfg["c1_windows"])
    cfg["c3_windows"] = int(cfg["c3_windows"])
    if cfg["policy"] not in ("rules", "stay"):
        sys.exit("core_ctrl: E2E_POLICY must be rules or stay")
    if cfg["delay_rule"] not in ("min", "share"):
        sys.exit("core_ctrl: E2E_DELAY_RULE must be min or share")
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
    state = {f: policy.FlowState() for f in FLOWS}

    stop = {"sig": None}

    def on_signal(signum, _frame):
        stop["sig"] = signum
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    t_start = time.time()
    cfg["t0"] = float(os.environ.get("E2E_T0") or t_start)
    cal_end = cfg["t0"] + cfg["cal_s"]
    # calibration: fastest UL and DL one-way delay and sequence range of the replies read until cal_end
    cal = {f: {"ul": None, "dl": None, "lo": None, "hi": None} for f in ("rob", "prb")}
    ref = None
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
        snap = {"t": t, "rob": rob.read(cfg["deadline_ms"], t), "prb": prb.read(cfg["deadline_ms"], t),
                "cnt": cnt.read(cfg["window_s"])}
        # the reads of the last c4_probe_s seconds (window edge half a window back: read times vary a little)
        snap["prb_win"] = prb.share_since(t - cfg["c4_probe_s"] + cfg["window_s"] / 2)
        snap["prb_min_win"] = prb.min_since(t - cfg["c4_probe_s"] + cfg["window_s"] / 2)
        snap["rob_ul_min_w"] = rob.min_since(t - cfg["min_ul_win_s"] + cfg["window_s"] / 2)[1]
        if ref is None and t < cal_end + cfg["window_s"] / 2:   # the read just after cal_end has the last packets
            for f, x in (("rob", snap["rob"]), ("prb", snap["prb"])):
                c = cal[f]
                for dr in ("ul", "dl"):
                    v = x[dr + "_min"]
                    if v is not None:
                        c[dr] = v if c[dr] is None else min(c[dr], v)
                if x["seq_lo"] is not None:
                    c["lo"] = x["seq_lo"] if c["lo"] is None else min(c["lo"], x["seq_lo"])
                    c["hi"] = x["seq_hi"] if c["hi"] is None else max(c["hi"], x["seq_hi"])
        elif ref is None:
            ref = {"rob_ul": cal["rob"]["ul"], "rob_dl": cal["rob"]["dl"],
                   "prb_ul": cal["prb"]["ul"], "prb_dl": cal["prb"]["dl"]}
            print("core_ctrl: calibration " + " ".join(
                f"{f}_seq={cal[f]['lo']}-{cal[f]['hi']} {f}_ul={_v(cal[f]['ul'])} {f}_dl={_v(cal[f]['dl'])}"
                for f in ("rob", "prb")), flush=True)
        snap["ref"] = ref
        for d in policy.decide(snap, state, cfg):
            f, st = d["flow"], state[d["flow"]]
            result = ""
            if d["action"] == "MOVE":
                result = "ok" if nef.post(f) else "fail"
                if result == "ok":
                    st.on_b, st.cause, st.last_move_t, st.pending = True, d["rule"], t, ("MOVE", t)
                else:   # the NEF refused the request: PSA-B is not a target for a time
                    st.blocked_until = t + cfg["fail_block_s"]
                st.c1_streak, st.c3_streak, st.c4_good_since = 0, 0, None
            elif d["action"] == "RETURN":
                result = "ok" if nef.delete(f) else "fail"
                if result == "ok":
                    st.on_b, st.cause, st.last_move_t, st.pending = False, "", t, ("RETURN", t)
                st.c1_streak, st.c3_streak, st.c4_good_since = 0, 0, None
            pw = snap["prb_win"]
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
                     "prb_win_n": pw[0], "prb_win_in": None if pw[1] is None else min(pw[1], pw[2]),
                     "rob_dl_min": r["dl_min"], "rob_ul_min_w": snap["rob_ul_min_w"],
                     "prb_win_ul_min": snap["prb_min_win"][1], "prb_win_dl_min": snap["prb_min_win"][2],
                     "ref_rob_ul": (ref or {}).get("rob_ul"), "ref_rob_dl": (ref or {}).get("rob_dl"),
                     "ref_prb_ul": (ref or {}).get("prb_ul"), "ref_prb_dl": (ref or {}).get("prb_dl"),
                     "c1_streak": st.c1_streak, "c3_streak": st.c3_streak,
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
