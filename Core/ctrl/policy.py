"""Policy of the core controller (phase 5, Stage 5): snapshot in, one decision per flow out.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.4 (rules C1 delay, C2 load, C3 failure,
C4 return; stability: hysteresis, dwell time, target check, one move per flow per window, confirmation).

Step 2 of Stage 5: rules C1 and C4 for the robot flow. Step 3: rule C3 (exit fault) for the robot flow.
The camera flow has no delay input (C2 comes later): STAY.

Decision: dict with flow, action (STAY | MOVE | RETURN), target (a | b | ""), rule ("" or C1, C4), reason.
MOVE = TI request (POST) to PSA-B; RETURN = DELETE of the TI subscription (back to PSA-A).

Metric: worst share within the deadline = min(UL share, DL share) of the robot replies in one window (a lost
packet counts as a miss). Below 50 % means that the median one-way delay in one direction is above the deadline.
Start values (proposal of 8 Dec; per-window data of the runs of 8 Dec, 1 s windows of 100 robot packets):
  - PSA-A with 10 ms N9 delay (idle-b0-20261208-120139): 58 of 58 windows at 0 %.
  - PSA-A with 0 ms (ti-rob-b0-20261208-121343) and PSA-B (same run; idle-static-20261208-114101): 110 windows,
    lowest 58.2 %; 15 windows below 80 % (radio). Thus C1 at < 50 % does not trigger on a good path.
  - Probe-like samples (every 10th robot packet, 5 s windows of 50 packets): PSA-A 0 ms lowest 44 %, median
    74 % (first 20 s of the run) and 96-100 % (later); PSA-A 10 ms always 0 %. Real probe on PSA-A with 10 ms
    (idle-ctrl-20261208-123622): always 0 %. Thus C4 at >= 70 % for 10 s gives hysteresis to C1 (50 %).
C3 (proposal of 8 Dec): fewer than 50 % of the expected robot replies (window / irtt interval = 100) in 2 windows in
a row. Robot replies per 1 s window in the runs of 8 Dec without a fault: 97 to 103 (idle-ctrl-20261208-123622,
c1-delay-ctrl-20261208-124912). When the path is cut, irtt writes no line at all (no line for a lost packet), so
the input is the number of replies, not the loss count. C3 has priority over C1 and C4 and does not wait for the
hold time (a fault is urgent). On PSA-B: RETURN and block PSA-B for fail_block_s. On PSA-A: MOVE to PSA-B if it is
not blocked; the move confirmation (counters) catches a fault that is not on the exit (for example the radio).

Minimum rules (cfg delay_rule = min; decided by Ali on 8 Dec, notes/phase5-stage5-core-ctrl.md sections 7 and 8).
delay_rule = share keeps the rules above unchanged (comparison runs).
  Reference: the fastest UL and DL one-way delay of the robot and of the probe in the first cal_s (20 s) of the
  timeline (core_ctrl.py). The radio tail does not touch the fastest packets; if they get slower, the delay comes
  from the path (the CN). No C1 or C4 decision before the reference is set (C3 needs no reference).
  C1: a window is flagged if the robot DL minimum of the window (1 s) > reference + min_dl_ms (1 ms, tied to the CN
  PDB: TS 23.501 Table 5.7.4-1 NOTE 4, 5QI 82), or the robot UL minimum over the last min_ul_win_s (5 s) >
  reference + min_ul_ms (3 ms, our choice from the data: UL radio variance), or the worst share < c1_low_pct (the
  present rule: a queue can leave the minimum low). MOVE after c1_windows (3) flagged windows in a row.
  Replay on 22 runs not used for tuning (8 Dec): 0 flagged good windows, 0 false moves, detection 3 s (DL or both
  directions) and 7 s (UL only, synthetic); the 3 s UL window flagged 6 good windows.
  C4: the probe on PSA-A over the last c4_probe_s (5 s) has DL minimum <= reference + min_dl_ms and UL minimum <=
  reference + min_ul_ms, for c4_dwell_s (10 s). The present C4 (worst share >= 70 %) passed in 30 of 111 probe
  windows with +5 ms on PSA-A (c1-mild ctrl runs of 8 Dec) and returned the robot to a slow PSA-A once.
"""


class FlowState:
    """Per-flow stability state. The policy updates the streaks; core_ctrl.py records the result of each action."""
    def __init__(self):
        self.on_b = False           # TI subscription open (the controller moved the flow to PSA-B)
        self.cause = ""             # rule of the open move (C1)
        self.last_move_t = None     # time of the last MOVE or RETURN that the NEF accepted
        self.pending = None         # (action, time) until the counters confirm the new exit
        self.c1_streak = 0          # windows in a row with the C1 condition
        self.c3_streak = 0          # windows in a row with the C3 condition
        self.c4_good_since = None   # start time of the C4 condition (probe in budget)
        self.c1_why = ""            # parts of the C1 condition in the last window (minimum rule)
        self.blocked_until = 0.0    # PSA-B blocked as target after a failed move


def _min(a, b):
    return None if a is None or b is None else min(a, b)


def _stay(flow, reason, rule=""):
    return {"flow": flow, "action": "STAY", "target": "", "rule": rule, "reason": reason}


def decide(snap, state, cfg):
    """snap: the inputs of this window (core_ctrl). state: flow -> FlowState. cfg: configuration values.
    Returns a list of decisions, one per flow."""
    out = []
    for f in cfg["flows"]:
        if f != "rob" or cfg["policy"] == "stay":
            out.append(_stay(f, "no rule for this flow yet" if cfg["policy"] != "stay" else "policy stay"))
            continue
        out.append(_robot(snap, state[f], cfg))
    return out


def _robot(snap, s, cfg):
    t, r = snap["t"], snap["rob"]
    worst = _min(r["ul_in"], r["dl_in"])
    a, b = snap["cnt"].get("rob_ul_a"), snap["cnt"].get("rob_ul_b")
    low, high = cfg["c1_low_pct"], cfg["c4_high_pct"]

    # confirmation of the last move: the counters show the robot uplink on the new exit (80 % of the window)
    if s.pending is not None:
        act, t_act = s.pending
        want, other = (b, a) if act == "MOVE" else (a, b)
        if want is not None and other is not None and want + other > 0 and want >= 0.8 * (want + other):
            s.pending = None
            return _stay("rob", f"{act} confirmed after {t - t_act:.1f} s")
        if t - t_act <= cfg["confirm_s"]:
            return _stay("rob", f"wait for confirmation of {act}")
        s.pending = None
        if act == "MOVE":
            s.blocked_until = t + cfg["fail_block_s"]
            return {"flow": "rob", "action": "RETURN", "target": "a", "rule": s.cause,
                    "reason": f"MOVE not confirmed in {cfg['confirm_s']:.0f} s: back to PSA-A, PSA-B blocked "
                              f"{cfg['fail_block_s']:.0f} s"}
        return _stay("rob", f"RETURN not confirmed in {cfg['confirm_s']:.0f} s")

    # C3: too few robot replies on the current exit (fault of the exit)
    exp_n = cfg["window_s"] / cfg["rob_interval_s"]
    s.c3_streak = s.c3_streak + 1 if r["n"] < cfg["c3_min_pct"] / 100 * exp_n else 0
    if s.c3_streak >= cfg["c3_windows"]:
        why = f"{r['n']} of {exp_n:.0f} replies in {s.c3_streak} windows"
        if s.on_b:
            s.blocked_until = t + cfg["fail_block_s"]
            return {"flow": "rob", "action": "RETURN", "target": "a", "rule": "C3",
                    "reason": f"{why} on PSA-B: back to PSA-A, PSA-B blocked {cfg['fail_block_s']:.0f} s"}
        if t >= s.blocked_until:
            return {"flow": "rob", "action": "MOVE", "target": "b", "rule": "C3", "reason": f"{why} on PSA-A"}
        return _stay("rob", f"C3 met on PSA-A ({why}), PSA-B blocked for {s.blocked_until - t:.0f} s", "C3")

    use_min = cfg["delay_rule"] == "min"
    ref = snap.get("ref")
    if use_min and ref is None:
        return _stay("rob", "calibration of the reference (no C1 or C4 decision)")

    if not s.on_b:
        # C1: the robot misses the deadline on PSA-A in c1_windows windows in a row
        why = []
        if worst is not None and worst < low:
            why.append(f"worst share {_p(worst)} < {low:.0f} %")
        if use_min:
            dmin, umin = r["dl_min"], snap["rob_ul_min_w"]
            if dmin is not None and ref["rob_dl"] is not None and dmin > ref["rob_dl"] + cfg["min_dl_ms"]:
                why.append(f"DL min {dmin:.2f} ms > ref {ref['rob_dl']:.2f} + {cfg['min_dl_ms']:g} ms")
            if umin is not None and ref["rob_ul"] is not None and umin > ref["rob_ul"] + cfg["min_ul_ms"]:
                why.append(f"UL min ({cfg['min_ul_win_s']:g} s) {umin:.2f} ms > ref {ref['rob_ul']:.2f} + "
                           f"{cfg['min_ul_ms']:g} ms")
        s.c1_streak = s.c1_streak + 1 if why else 0
        s.c1_why = "; ".join(why)
        if s.c1_streak < cfg["c1_windows"]:
            return _stay("rob", f"on PSA-A, worst share {_p(worst)}{', ' + s.c1_why if s.c1_why else ''} "
                                f"(C1 {s.c1_streak}/{cfg['c1_windows']})")
        if t < s.blocked_until:
            return _stay("rob", f"C1 met, PSA-B blocked for {s.blocked_until - t:.0f} s", "C1")
        if s.last_move_t is not None and t - s.last_move_t < cfg["hold_s"]:
            return _stay("rob", f"C1 met, hold {cfg['hold_s'] - (t - s.last_move_t):.0f} s after the last move", "C1")
        return {"flow": "rob", "action": "MOVE", "target": "b", "rule": "C1",
                "reason": f"{s.c1_why} in {s.c1_streak} windows" if use_min else
                          f"worst share {_p(worst)} < {low:.0f} % in {s.c1_streak} windows"}

    # on PSA-B. C4: the probe on PSA-A meets the deadline (sliding window) for the dwell time
    n, pul, pdl = snap["prb_win"]
    pw = _min(pul, pdl)
    enough = n >= 0.8 * cfg["c4_probe_s"] / cfg["probe_interval_s"]
    if use_min:
        _, mul, mdl = snap["prb_min_win"]
        good = (mul is not None and mdl is not None and ref["prb_ul"] is not None and ref["prb_dl"] is not None
                and mdl <= ref["prb_dl"] + cfg["min_dl_ms"] and mul <= ref["prb_ul"] + cfg["min_ul_ms"])
        ptxt = (f"probe min UL/DL {_ms(mul)}/{_ms(mdl)} (ref {_ms(ref['prb_ul'])}/{_ms(ref['prb_dl'])} + "
                f"{cfg['min_ul_ms']:g}/{cfg['min_dl_ms']:g} ms)")
    else:
        good = pw is not None and pw >= high
        ptxt = f"probe {_p(pw)}"
    if enough and good:
        if s.c4_good_since is None:
            s.c4_good_since = t
    else:
        s.c4_good_since = None
    good_s = 0.0 if s.c4_good_since is None else t - s.c4_good_since
    if good_s < cfg["c4_dwell_s"]:
        return _stay("rob", f"on PSA-B ({s.cause}), {ptxt} n={n} (C4 {good_s:.0f}/{cfg['c4_dwell_s']:.0f} s)")
    if s.last_move_t is not None and t - s.last_move_t < cfg["hold_s"]:
        return _stay("rob", "C4 met, hold after the last move", "C4")
    return {"flow": "rob", "action": "RETURN", "target": "a", "rule": "C4",
            "reason": f"probe on PSA-A: {ptxt} for {good_s:.0f} s" if use_min else
                      f"probe on PSA-A {_p(pw)} >= {high:.0f} % for {good_s:.0f} s"}


def _p(v):
    return "-" if v is None else f"{v:.0f} %"


def _ms(v):
    return "-" if v is None else f"{v:.2f}"
