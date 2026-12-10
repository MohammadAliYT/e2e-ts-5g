"""Decide step of the core controller (phase 5, Stage 5): snapshot in, one decision per flow out.
Equivalent of Controller/xapp/e2e_ctrl/decide/decide.c (RAN controller).

Order in each window (notes/phase5-stage5-two-flow.md section 3). The flows are ranked by the default priority level
of their 5QI (cfg "rank", config.py): robot (5QI 82, level 19) before camera (5QI 4, level 50).
  1. A pending move (act.py) of a flow gives its decision: wait, confirmed, or not confirmed (a MOVE then returns to
     PSA-A; decide/stability.py has blocked PSA-B). While a move of any flow is pending, no other flow moves in
     this window (one move at a time: the counters confirm one flow at a time).
  2. The rules of each other flow (rules.robot: C3, C1, C4; rules.camera: C2, trial return). The rules run also
     when their move is held back, so their streaks stay current.
  3. Conflict: C1 of the robot and C2 of the camera on the same exit: the lower-priority flow (camera) moves, the
     robot waits.
  4. When a camera move away from the robot's exit is confirmed, the C1 streak of the robot is set to 0: C1 needs
     c1_windows new flagged windows, all after the confirmation (reason: note section 3).
  5. Otherwise at most one move per window: the move of the flow with the higher priority.
  6. Camera arrival on the robot's exit (added 10 Dec): the camera arrived on the robot's exit less than c2_trial_s
     ago (a C2 move or a trial return) and its delivered share there is not yet known good (below c2_min_pct, or no
     value): a C1 MOVE of the robot waits. C2 needs c2_windows decisions to mark the exit full, C1 needs c1_windows:
     without this item C1 can move the robot first, and the robot makes two moves for a load that the camera move
     removes (run e-trial-fail-ctrl-min-20261209-213351: robot to PSA-B 3 s after the camera trial, back 15 s
     later). When the camera then leaves, item 4 resets the C1 streak. A slow exit with a camera that is good there
     does not hold the robot.
Decision: dict with flow, action (STAY | MOVE | RETURN), target (a | b | ""), rule, reason, and optional marks for
stability.py: block (a point to block), full, block_len, trial, trial_ok (camera, rules.camera).
"""
from . import rules
from .rules import CamMem, RuleMem   # noqa: F401  (re-export for core_ctrl.py)
from .stability import FlowStab      # noqa: F401

RULES = {"rob": rules.robot, "cam": rules.camera}


def new_mem(flow):
    """Rule memory of a flow."""
    return CamMem() if flow == "cam" else RuleMem()


def run(snap, mem, cfg):
    """snap: Snapshot; mem: flow -> rule memory; cfg: configuration. Returns a list of decisions, one per flow, in
    the order of cfg["flows"]."""
    if cfg["policy"] == "stay":
        return [rules._stay(f, "policy stay") for f in cfg["flows"]]
    order = cfg["rank"]
    out, busy = {}, []
    for f in order:
        e = snap.entities[f]
        p = e.stability.pending
        if p is not None:
            out[f] = _pending(f, e, p, snap.t, cfg)
            busy.append(f)
    for f in order:
        if f not in out:
            out[f] = RULES[f](snap, snap.entities[f], mem[f], cfg)

    rob, cam = snap.entities.get("rob"), snap.entities.get("cam")
    pc = cam.stability.pending if cam is not None else None
    if pc is not None and pc.status == "confirmed" and rob is not None and rules._other(cam.serving) == rob.serving:
        mem["rob"].c1_streak = 0     # item 4: the camera left the robot's exit

    if ("rob" in out and "cam" in out and out["rob"]["action"] == "MOVE" and out["rob"]["rule"] == "C1"
            and cam.serving == rob.serving):
        cs = cam.stability
        sh = cam.metrics.get(f"share_w_{cam.serving}")
        if (cs.arrive_x == cam.serving and cs.arrive_t is not None and snap.t - cs.arrive_t <= cfg["c2_trial_s"]
                and (sh is None or sh < cfg["c2_min_pct"])):
            out["rob"] = _held(out["rob"], f"camera arrived on PSA-{cam.serving.upper()} {snap.t - cs.arrive_t:.0f} s "
                                           f"ago, delivered {'-' if sh is None else f'{sh:.1f} %'}: C2 first (item 6)")

    if busy:
        for f in order:
            if f not in busy and out[f]["action"] != "STAY":
                out[f] = _held(out[f], f"move of {busy[0]} pending (one move at a time)")
    else:
        movers = [f for f in order if out[f]["action"] != "STAY"]
        if ("rob" in movers and "cam" in movers and out["rob"]["rule"] == "C1" and out["cam"]["rule"] == "C2"
                and cam.serving == rob.serving):
            out["rob"] = _held(out["rob"], f"camera leaves PSA-{cam.serving.upper()} first (C2 on the robot's exit, "
                                           f"lower priority)")
            movers = ["cam"]
        for f in movers[1:]:
            out[f] = _held(out[f], f"one move per window: {movers[0]} moves")
    return [out[f] for f in cfg["flows"]]


def _held(d, why):
    """A MOVE or RETURN that waits: STAY with the rule and the reason of the move. The marks of the observation
    (full, block_len, trial_ok) stay; the marks of the move (block, trial) go."""
    h = {k: v for k, v in d.items() if k not in ("block", "trial")}
    h.update(action="STAY", target="", reason=f"{d['action']} held: {why} ({d['reason']})")
    return h


def _pending(f, e, p, t, cfg):
    if p.status == "confirmed":
        return rules._stay(f, f"{p.action} confirmed after {t - p.since_t:.1f} s")
    if p.status == "wait":
        return rules._stay(f, f"wait for confirmation of {p.action}")
    if p.action == "MOVE":
        return {"flow": f, "action": "RETURN", "target": "a", "rule": e.stability.cause,
                "reason": f"MOVE not confirmed in {cfg['confirm_s']:.0f} s: back to PSA-A, PSA-B blocked "
                          f"{cfg['fail_block_s']:.0f} s"}
    return rules._stay(f, f"RETURN not confirmed in {cfg['confirm_s']:.0f} s")
