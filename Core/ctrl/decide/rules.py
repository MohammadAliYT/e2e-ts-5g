"""Rules of the core controller (phase 5, Stage 5): C1 (delay), C3 (fault), C4 (return) for the robot flow; C2 (load)
and the trial return for the camera flow (camera(), at the end of this file).
Equivalent of Controller/xapp/e2e_ctrl/decide/policy.c (RAN controller). Input: the snapshot (snapshot.py) and the
rule memory of the flow (RuleMem: streaks and dwell timer). Hold and block come from the snapshot (stability).
A decision may carry "block": "b" (C3 return): decide/stability.py then blocks PSA-B.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.4 (rules C1 delay, C2 load, C3 failure,
C4 return; stability: hysteresis, dwell time, target check, one move per flow per window, confirmation).

Step 2 of Stage 5: rules C1 and C4 for the robot flow. Step 3: rule C3 (exit fault) for the robot flow.
Step 4 (two flows, notes/phase5-stage5-two-flow.md): rule C2 and the trial return for the camera flow.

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


class RuleMem:
    """Rule memory of one flow (RAN: policy_mem_t)."""
    def __init__(self):
        self.c1_streak = 0          # windows in a row with the C1 condition
        self.c3_streak = 0          # windows in a row with the C3 condition
        self.c4_good_since = None   # start time of the C4 condition (probe in budget)
        self.c1_why = ""            # parts of the C1 condition in the last window (minimum rule)

    def reset(self):
        """After each MOVE or RETURN request."""
        self.c1_streak, self.c3_streak, self.c4_good_since = 0, 0, None


def _min(a, b):
    return None if a is None or b is None else min(a, b)


def _stay(flow, reason, rule=""):
    return {"flow": flow, "action": "STAY", "target": "", "rule": rule, "reason": reason}


def robot(snap, e, s, cfg):
    """snap: Snapshot; e: the robot Entity; s: its RuleMem; cfg: configuration. Returns one decision."""
    t, r = snap.t, e.metrics
    worst = _min(r["ul_in"], r["dl_in"])
    low, high = cfg["c1_low_pct"], cfg["c4_high_pct"]
    on_b = e.serving == "b"
    blocked_until = e.stability.blocked_until.get("b", 0.0)
    last_move_t = e.stability.last_move_t

    # C3: too few robot replies on the current exit (fault of the exit)
    exp_n = cfg["window_s"] / cfg["rob_interval_s"]
    s.c3_streak = s.c3_streak + 1 if r["n"] < cfg["c3_min_pct"] / 100 * exp_n else 0
    if s.c3_streak >= cfg["c3_windows"]:
        why = f"{r['n']} of {exp_n:.0f} replies in {s.c3_streak} windows"
        if on_b:
            return {"flow": "rob", "action": "RETURN", "target": "a", "rule": "C3", "block": "b",
                    "reason": f"{why} on PSA-B: back to PSA-A, PSA-B blocked {cfg['fail_block_s']:.0f} s"}
        if t >= blocked_until:
            return {"flow": "rob", "action": "MOVE", "target": "b", "rule": "C3", "reason": f"{why} on PSA-A"}
        return _stay("rob", f"C3 met on PSA-A ({why}), PSA-B blocked for {blocked_until - t:.0f} s", "C3")

    use_min = cfg["delay_rule"] == "min"
    ref = snap.ref
    if use_min and ref is None:
        return _stay("rob", "calibration of the reference (no C1 or C4 decision)")

    if not on_b:
        # C1: the robot misses the deadline on PSA-A in c1_windows windows in a row
        why = []
        if worst is not None and worst < low:
            why.append(f"worst share {_p(worst)} < {low:.0f} %")
        if use_min:
            dmin, umin = r["dl_min"], r["ul_min_w"]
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
        if t < blocked_until:
            return _stay("rob", f"C1 met, PSA-B blocked for {blocked_until - t:.0f} s", "C1")
        if last_move_t is not None and t - last_move_t < cfg["hold_s"]:
            return _stay("rob", f"C1 met, hold {cfg['hold_s'] - (t - last_move_t):.0f} s after the last move", "C1")
        return {"flow": "rob", "action": "MOVE", "target": "b", "rule": "C1",
                "reason": f"{s.c1_why} in {s.c1_streak} windows" if use_min else
                          f"worst share {_p(worst)} < {low:.0f} % in {s.c1_streak} windows"}

    # on PSA-B. C4: the probe on PSA-A meets the deadline (sliding window) for the dwell time
    pa = snap.points["a"].metrics
    n, pul, pdl = pa["win_n"], pa["win_ul_in"], pa["win_dl_in"]
    pw = _min(pul, pdl)
    enough = n >= 0.8 * cfg["c4_probe_s"] / cfg["probe_interval_s"]
    if use_min:
        mul, mdl = pa["win_ul_min"], pa["win_dl_min"]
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
        return _stay("rob", f"on PSA-B ({e.stability.cause}), {ptxt} n={n} (C4 {good_s:.0f}/{cfg['c4_dwell_s']:.0f} s)")
    if last_move_t is not None and t - last_move_t < cfg["hold_s"]:
        return _stay("rob", "C4 met, hold after the last move", "C4")
    return {"flow": "rob", "action": "RETURN", "target": "a", "rule": "C4",
            "reason": f"probe on PSA-A: {ptxt} for {good_s:.0f} s" if use_min else
                      f"probe on PSA-A {_p(pw)} >= {high:.0f} % for {good_s:.0f} s"}


def _p(v):
    return "-" if v is None else f"{v:.0f} %"


def _ms(v):
    return "-" if v is None else f"{v:.2f}"


class CamMem:
    """Rule memory of the camera flow."""
    def __init__(self):
        self.c2_streak = 0          # decisions in a row with the C2 condition on the serving exit

    def reset(self):
        """After each MOVE or RETURN request."""
        self.c2_streak = 0


def _other(x):
    return "b" if x == "a" else "a"


def _to(x):
    """Action and target to reach exit x: MOVE = TI request (PSA-B), RETURN = DELETE (PSA-A)."""
    return ("MOVE", "b") if x == "b" else ("RETURN", "a")


def camera(snap, e, s, cfg):
    """Rule C2 and the trial return (_camera), and the end of a good arrival: no full mark of the serving exit for
    c2_trial_s after the camera arrived on it gives the mark "arrive_ok" (stability.py sets the block time of that
    exit back to c2_block_s)."""
    d = _camera(snap, e, s, cfg)
    st, x = e.stability, e.serving
    if (not d.get("full") and st.arrive_x == x and st.arrive_t is not None
            and snap.t - st.arrive_t > cfg["c2_trial_s"]):
        d = dict(d, arrive_ok=x)
    return d


def _camera(snap, e, s, cfg):
    """Rule C2 (load) and the trial return of the camera (notes/phase5-stage5-two-flow.md section 4).
    snap: Snapshot; e: the camera Entity; s: its CamMem. Returns one decision.

    C2: the delivered share of the serving exit x (camera packets at the DN / camera packets into the PSA of x, over
    the last c2_win_s) is below c2_min_pct in c2_windows decisions in a row: x is full. The decision marks x full
    ("full": x; stability.py blocks x for its block time) and moves the camera to the other exit y if y is not
    blocked. If the robot is on x too, the camera leaves x also when y is blocked: the edge and the robot's exit are
    kept for the higher-priority flow (section 3). C2 does not wait for the hold time (a full exit loses packets
    now; the block of the full exit prevents a ping-pong). A full mark of x within c2_trial_s after the camera
    arrived on x (a C2 move or a trial return; stability.py arrive_x, arrive_t) doubles the block time of x (at most
    c2_block_max_s): with both exits full, the camera then tries the other exit after 60 s, 120 s, 240 s, ... An
    arrival that has no full mark of its exit for c2_trial_s sets the block time of that exit back to c2_block_s
    ("arrive_ok").
    Trial return (rule C4 of the camera): on PSA-B and not full: back to PSA-A when PSA-A is not blocked (no full
    mark for its block time), not in the hold time, and not while the robot is on PSA-A and PSA-A had a full mark
    in the last 2 block times. A trial that has no full mark of PSA-A for c2_trial_s sets the block time of PSA-A
    back to c2_block_s ("trial_ok")."""
    t, m, st = snap.t, e.metrics, e.stability
    x = e.serving
    y = _other(x)
    share = m.get(f"share_w_{x}")
    lim, n = cfg["c2_min_pct"], cfg["c2_windows"]
    s.c2_streak = s.c2_streak + 1 if share is not None and share < lim else 0
    rob = snap.entities.get("rob")
    rob_here = rob is not None and rob.serving == x
    X, Y = x.upper(), y.upper()
    stxt = "-" if share is None else f"{share:.1f} %"
    blk = st.blocked_until.get(y, 0.0)

    if s.c2_streak >= n:
        trial_fail = x == "a" and st.trial_t is not None and t - st.trial_t <= cfg["c2_trial_s"]
        arrived = st.arrive_x == x and st.arrive_t is not None and t - st.arrive_t <= cfg["c2_trial_s"]
        blen = st.block_len.get(x, cfg["c2_block_s"])
        if trial_fail or arrived:
            blen = min(2 * blen, cfg["c2_block_max_s"])
        why = (f"PSA-{X} full: delivered {stxt} < {lim:g} % over {cfg['c2_win_s']:g} s in {s.c2_streak} decisions, "
               f"PSA-{X} blocked {blen:.0f} s" + (" (trial failed: block time doubled)" if trial_fail else
                                                  f" (full {t - st.arrive_t:.0f} s after the move to PSA-{X}: block "
                                                  f"time doubled)" if arrived else ""))
        mark = {"full": x, "block_len": blen}
        if t >= blk or rob_here:
            act, tgt = _to(y)
            if t < blk:
                why += f"; PSA-{Y} blocked for {blk - t:.0f} s, but the robot is on PSA-{X} (robot first)"
            return dict({"flow": "cam", "action": act, "target": tgt, "rule": "C2", "reason": why}, **mark)
        return dict(_stay("cam", f"{why}; PSA-{Y} blocked for {blk - t:.0f} s: stay", "C2"), **mark)

    info = f"on PSA-{X}, delivered {stxt} (C2 {s.c2_streak}/{n})"
    if x == "b":
        blk_a = st.blocked_until.get("a", 0.0)
        lf, blen_a = st.last_full_t.get("a"), st.block_len.get("a", cfg["c2_block_s"])
        if t < blk_a:
            return _stay("cam", f"{info}; PSA-A blocked for {blk_a - t:.0f} s (no trial return)")
        if rob is not None and rob.serving == "a" and lf is not None and t - lf < 2 * blen_a:
            return _stay("cam", f"{info}; robot on PSA-A and PSA-A full {t - lf:.0f} s ago (< 2 x {blen_a:.0f} s): "
                                f"no trial return")
        if st.last_move_t is not None and t - st.last_move_t < cfg["hold_s"]:
            return _stay("cam", f"{info}; hold {cfg['hold_s'] - (t - st.last_move_t):.0f} s after the last move")
        return {"flow": "cam", "action": "RETURN", "target": "a", "rule": "C4", "trial": True,
                "reason": f"trial return: PSA-A without a full mark for its block time ({blen_a:.0f} s)"}
    if st.trial_t is not None and t - st.trial_t > cfg["c2_trial_s"]:
        return dict(_stay("cam", f"{info}; trial on PSA-A good for {cfg['c2_trial_s']:g} s: block time of PSA-A "
                                 f"back to {cfg['c2_block_s']:.0f} s"), trial_ok=True)
    return _stay("cam", info)
