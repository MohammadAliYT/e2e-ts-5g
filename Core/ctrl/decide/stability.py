"""Stability memory of each flow (phase 5, Stage 5): last move, its cause, blocked target. Equivalent of
Controller/xapp/e2e_ctrl/decide/stability.c (RAN controller).

Hold (ping-pong guard): no new move of a flow for hold_s after its last accepted move (checked in rules.py with the
snapshot). Block: PSA-B is not a target for fail_block_s after a failed move (NEF refused, or no confirmation) or a
C3 return.
"""


class FlowStab:
    def __init__(self):
        self.cause = ""            # rule of the open move (C1, C3)
        self.last_move_t = None    # time of the last MOVE or RETURN that the NEF accepted
        self.blocked_until = 0.0   # PSA-B blocked as target until this time

    def block(self, t, cfg):
        self.blocked_until = t + cfg["fail_block_s"]

    def note_result(self, action, ok, rule, t, cfg):
        """Result of a MOVE or RETURN request at time t (ok = the NEF accepted it)."""
        if action == "MOVE":
            if ok:
                self.cause, self.last_move_t = rule, t
            else:   # the NEF refused the request: PSA-B is not a target for a time
                self.block(t, cfg)
        elif action == "RETURN" and ok:
            self.cause, self.last_move_t = "", t

    def note_confirmation(self, pending, t, cfg):
        """Confirmation result of act.py: a MOVE without confirmation blocks PSA-B."""
        if pending is not None and pending.status == "failed" and pending.action == "MOVE":
            self.block(t, cfg)
