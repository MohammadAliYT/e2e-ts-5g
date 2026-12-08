"""Policy of the core controller (phase 5, Stage 5): snapshot in, one decision per flow out.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.4 (rules C1 delay, C2 load, C3 failure,
C4 return; stability: hysteresis, dwell time, target check, one move per flow per window, confirmation).

Skeleton (step 1 of Stage 5): the policy returns STAY for each flow. The rules come in the next steps
(C1 and C4, then C3, then C2). The interface stays the same, so a rule replaces only decide().

Decision: dict with flow, action (STAY | MOVE | RETURN), target (a | b | ""), rule ("" or C1..C4), reason.
MOVE = TI request (POST) to PSA-B; RETURN = DELETE of the TI subscription (back to PSA-A).
"""


def decide(snap, state, cfg):
    """snap: the inputs of this window (core_ctrl.snapshot). state: per-flow controller state
    (core_ctrl.FlowState). cfg: the configuration values. Returns a list of decisions, one per flow."""
    return [{"flow": f, "action": "STAY", "target": "", "rule": "", "reason": "skeleton"} for f in cfg["flows"]]
