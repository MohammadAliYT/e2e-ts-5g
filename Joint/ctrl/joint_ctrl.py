#!/usr/bin/env python3
"""Joint controller (phase 6, notes/phase6-joint-controller.md section 3): decides the handovers and the PSA changes.

One window per second:
  1. read        radio values of the xApp (radio_inputs.py), packets of UE2, counters, GTP-U echo (echo.py), uplink noise of the DUs (noise.py)
  2. radio rules joint_rules/radio.py, joint_rules/late.py          -> handover wanted?
  3. core rules  Core/ctrl/decide with joint_rules/core_rules.py    -> PSA change wanted?
  4. order       joint_rules/order.py                               -> at most one move
  5. act         handover.py: command to the xApp; Core/ctrl/act.py: TI request to the NEF
  6. log         decisions.csv and ctrl-ti.log (as the core controller, plus the echo), ran_decide.csv (as the xApp)

From Core/ctrl it uses the files act, config, decide, decision_log, inputs, snapshot and state without a change. Core/ctrl stays the
controller of the modes core and both. Configuration: jconfig.py, and the variables in Core/ctrl/core_ctrl.py.
Started by Joint/exp/joint-run.sh in mode joint. Python 3 standard library."""
import os
import signal
import sys
import time

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "Core", "ctrl"), _here):
    sys.path.insert(0, _p)
import act                              # noqa: E402
import config                           # noqa: E402
import decide                           # noqa: E402
import decision_log                     # noqa: E402
import echo                             # noqa: E402
import handover                         # noqa: E402
import inputs                           # noqa: E402
import jconfig                          # noqa: E402
import noise                            # noqa: E402
import snapshot                         # noqa: E402
import state                            # noqa: E402
from joint_rules import core_rules, ml_advice      # noqa: E402

ECHO_COLUMNS = ["echo_a", "echo_b", "ref_echo_a", "ref_echo_b"]
COLUMNS = list(decision_log.COLUMNS)
COLUMNS[COLUMNS.index("rule"):COLUMNS.index("rule")] = ECHO_COLUMNS


class Log(decision_log.DecisionLog):
    """Decision log of the core controller with the echo columns."""
    def __init__(self, path, cfg):
        core, decision_log.COLUMNS = decision_log.COLUMNS, COLUMNS
        try:
            super().__init__(path, cfg)
        finally:
            decision_log.COLUMNS = core

    def row(self, values):
        self.w.writerow([decision_log._fmt(values.get(c)) for c in COLUMNS])
        self.f.flush()


def build_snapshot(t, cfg, stats, c, st, ech, stab, pending):
    """Snapshot of the core controller, plus: UE2 dl_min_w (DL minimum over min_ul_win_s) and ul_share_w (UL share within the
    deadline over early_win_s); PSA echo (the last echo_n echo times in ms, None = lost) and echo_ref."""
    snap, half = snapshot.build(t, cfg, stats, c, st, stab, pending), cfg["window_s"] / 2
    m = snap.entities["rob"].metrics
    m["dl_min_w"] = st.hist["rob"].min_since(t - cfg["min_ul_win_s"] + half)[2]
    m["ul_share_w"] = st.hist["rob"].share_since(t - cfg["early_win_s"] + half)[1]
    for x, p in snap.points.items():
        p.metrics["echo"] = ech.last(x, cfg["echo_n"], t, cfg["echo_max_age_s"])
        p.metrics["echo_ref"] = ech.ref(x)
    return snap


def echo_values(snap):
    out = {}
    for x, p in snap.points.items():
        v = p.metrics["echo"]
        out[f"echo_{x}"] = None if not v else "lost" if v[-1] is None else v[-1]
        out[f"ref_echo_{x}"] = p.metrics["echo_ref"]
    return out


def main():
    cfg, flows = jconfig.load()
    run = config.env("E2E_RUN_DIR")
    tail = {f: inputs.IrttTail(os.path.join(run, n)) for f, n in (("rob", "robot-live.txt"), ("prb", "probe-live.txt"))}
    cnt = inputs.Counters(os.path.join(run, "counters.csv"))
    echo_tail = echo.EchoTail(os.path.join(run, "echo.csv"))
    nef = act.Nef(cfg["nef_url"], os.path.join(run, "ctrl-ti.log"), flows)
    open(nef.ti_log, "a").close()
    log = Log(os.path.join(run, "decisions.csv"), cfg)
    mem = {f: decide.new_mem(f) for f in cfg["flows"]}
    stab = {f: decide.FlowStab(cfg) for f in cfg["flows"]}

    stop = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda n, _f: stop.append(n))

    # windows 0.3 s after each full second: the rows of the xApp of that second are then in its files
    time.sleep((0.3 - time.time()) % 1.0)
    t_start = time.time()
    cfg["t0"] = float(os.environ.get("E2E_T0") or t_start)
    cal_end = cfg["t0"] + cfg["cal_s"]
    st, ech = state.State(cfg["flows"], cal_end, cfg["window_s"]), echo.EchoHistory(cfg["t0"], cal_end)
    noises = noise.Noise(os.environ.get("E2E_L1_DIR") or os.path.join(_here, "..", "..", "results", "f1-smoke"), cfg["t0"], cal_end)
    radio = handover.Radio(run, cfg, noises)
    core_rules.install(mem, cfg, radio.ue2_bad)
    advice = ml_advice.start(cfg, run)
    print(f"joint_ctrl: start {t_start:.3f}, {cfg['duration_s']:.0f} s, window {cfg['window_s']} s, "
          f"early_ho {cfg['early_ho']}, fast_psa {cfg['fast_psa']}, echo_return {cfg['echo_return']}, "
          f"noise_block {cfg['noise_block']}, radio_c3 {cfg['radio_c3']}, share_du {cfg['share_du']}, "
          f"target_check {cfg['target_check']}, ue1_c3 {cfg['ue1_c3']}, ml_advice {cfg['ml_advice']}, "
          f"calibration until {cal_end:.3f}", flush=True)
    flow_dir, k = {"rob": "ul", "cam": cfg["cam_dir"]}, 0
    while not stop:
        k += 1
        t_next = t_start + k * cfg["window_s"]
        if t_next > t_start + cfg["duration_s"]:
            break
        while not stop and time.time() < t_next:
            time.sleep(min(0.1, max(0.0, t_next - time.time())))
        if stop:
            break
        t = time.time()
        # 1. read
        stats = {}
        for name, src in tail.items():
            stats[name], rec = src.read(cfg["deadline_ms"], t)
            st.hist[name].add(rec, t)
        c = cnt.read(cfg["window_s"])
        st.cnt.add(t, c)
        st.ref.update(t, stats)
        ech.add(echo_tail.read(), t)
        noises.read(t)
        advice.read()
        pending = {}     # results of the running PSA changes
        for f in cfg["flows"]:
            pending[f] = nef.check_pending(f, c.get(f"{f}_{flow_dir[f]}_a"), c.get(f"{f}_{flow_dir[f]}_b"), t, cfg["confirm_s"])
            stab[f].note_confirmation(pending[f], t, cfg)
        snap = build_snapshot(t, cfg, stats, c, st, ech, stab, pending)
        # 2. radio rules. After a handover of UE2 the gap of its traffic is not a delay or a fault of the core
        if "ue2" in radio.read(t):
            mem["rob"].c1_streak = mem["rob"].c3_streak = 0
        # 3. core rules, 4. order, 5. handover command
        decisions = radio.step(decide.run(snap, mem, cfg), pending, t, decide._held, snap, mem["rob"].c1_streak)
        # 5. PSA change, 6. log
        for d in decisions:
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
            log.row(dict(decision_log.row_values(snap, d, mem[f], nef.sub.get(f, ""), result, c2_streak), **echo_values(snap)))

    nef.delete_all()
    log.close()
    radio.close()
    print(f"joint_ctrl: {f'stopped by signal {stop[0]}' if stop else 'end'} after {time.time() - t_start:.1f} s, "
          f"{k - 1} windows", flush=True)
    return 2 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
