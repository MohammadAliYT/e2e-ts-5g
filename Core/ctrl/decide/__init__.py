"""Decide step of the core controller (phase 5, Stage 5): snapshot in, one decision per flow out.
Equivalent of Controller/xapp/e2e_ctrl/decide/decide.c (RAN controller).

Order for each flow: policy "stay" or no rule for the flow: STAY. A pending move (act.py) first: wait, confirmed, or
not confirmed (a MOVE then returns to PSA-A; decide/stability.py has blocked PSA-B). Else the rules (rules.py).
Decision: dict with flow, action (STAY | MOVE | RETURN), target (a | b | ""), rule, reason, and optional block (a
point that stability.py blocks).
"""
from . import rules
from .rules import RuleMem          # noqa: F401  (re-export for core_ctrl.py)
from .stability import FlowStab     # noqa: F401


def run(snap, mem, cfg):
    """snap: Snapshot; mem: flow -> RuleMem; cfg: configuration. Returns a list of decisions, one per flow."""
    out = []
    for f in cfg["flows"]:
        if f != "rob" or cfg["policy"] == "stay":
            out.append(rules._stay(f, "no rule for this flow yet" if cfg["policy"] != "stay" else "policy stay"))
            continue
        e = snap.entities[f]
        p = e.stability.pending
        if p is not None:
            out.append(_pending(f, e, p, snap.t, cfg))
            continue
        out.append(rules.robot(snap, e, mem[f], cfg))
    return out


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
