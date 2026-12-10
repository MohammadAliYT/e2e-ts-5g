"""Stability memory of each flow (phase 5, Stage 5): last move, its cause, blocked targets, and for the camera the
block time of each exit and its trial return. Equivalent of Controller/xapp/e2e_ctrl/decide/stability.c (RAN
controller).

Hold (ping-pong guard): no new move of a flow for hold_s after its last accepted move (checked in rules.py with the
snapshot). Block: a point (exit) is not a target of the flow until blocked_until[point]:
  - PSA-B for fail_block_s after a failed move (NEF refused, or no confirmation) or a C3 return (robot and camera);
  - camera (rule C2, notes/phase5-stage5-two-flow.md section 4): an exit that C2 marks full, for its block time
    block_len[exit] (start c2_block_s). A full mark of an exit within c2_trial_s after the camera arrived on it (a
    C2 move or a trial return) doubles the block time of that exit (at most c2_block_max_s); an arrival that stays
    good for c2_trial_s sets it back to c2_block_s. Until 10 Dec only a failed trial return to PSA-A doubled it: with
    both exits full the camera then moved back and forth each c2_block_s (run e-both-full-ctrl-min-20261209-213750).
The rules give their marks in the decision ("block", "full", "block_len", "trial", "trial_ok", "arrive_ok"); apply() and
note_result() put them here.
"""


class FlowStab:
    def __init__(self, cfg=None):
        self.cause = ""            # rule of the open move (C1, C2, C3)
        self.last_move_t = None    # time of the last MOVE or RETURN that the NEF accepted
        self.blocked_until = {"a": 0.0, "b": 0.0}   # point -> not a target until this time
        base = cfg["c2_block_s"] if cfg else 0.0
        self.block_len = {"a": base, "b": base}     # camera: block time of an exit that C2 marks full
        self.last_full_t = {"a": None, "b": None}   # camera: time of the last full mark of each exit
        self.trial_t = None        # camera: time of the trial return to PSA-A (None: no trial open)
        self.arrive_x = None       # camera: exit of the last accepted move, until its first full mark or until
        self.arrive_t = None       #   c2_trial_s without one (None: no arrival open); time of that move

    def block(self, t, cfg, point="b", secs=None):
        """Block the point from t for secs (default fail_block_s); a later end that is set already stays. (Robot: all
        its blocks are t + fail_block_s with a growing t, so this is the same as the overwrite before 9 Dec.)"""
        self.blocked_until[point] = max(self.blocked_until[point], t + (cfg["fail_block_s"] if secs is None else secs))

    def apply(self, d, t, cfg):
        """Marks of a decision at time t, before the act step: block of a point, full mark of an exit (C2), end of a
        good trial."""
        if d.get("block"):
            self.block(t, cfg, d["block"])
        x = d.get("full")
        if x:
            self.last_full_t[x] = t
            self.block_len[x] = d.get("block_len", self.block_len[x])
            self.block(t, cfg, x, self.block_len[x])
            if x == "a":
                self.trial_t = None    # a trial ends with the first full mark of PSA-A
            if x == self.arrive_x:
                self.arrive_x = self.arrive_t = None   # an arrival ends with the first full mark of its exit
        if d.get("trial_ok"):
            self.block_len["a"], self.trial_t = cfg["c2_block_s"], None
        y = d.get("arrive_ok")
        if y:
            self.block_len[y] = cfg["c2_block_s"]
            self.arrive_x = self.arrive_t = None

    def note_result(self, action, ok, rule, t, cfg, trial=False):
        """Result of a MOVE or RETURN request at time t (ok = the NEF accepted it)."""
        if ok and action in ("MOVE", "RETURN"):
            self.arrive_x, self.arrive_t = ("b" if action == "MOVE" else "a"), t
        if action == "MOVE":
            if ok:
                self.cause, self.last_move_t = rule, t
            else:   # the NEF refused the request: PSA-B is not a target for a time
                self.block(t, cfg)
        elif action == "RETURN" and ok:
            self.cause, self.last_move_t = "", t
            if trial:
                self.trial_t = t

    def note_confirmation(self, pending, t, cfg):
        """Confirmation result of act.py: a MOVE without confirmation blocks PSA-B."""
        if pending is not None and pending.status == "failed" and pending.action == "MOVE":
            self.block(t, cfg)
