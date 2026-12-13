"""Radio rules of the joint controller (phase 6): coverage and degradation, and the stability check of a handover.
Copy of the rules of the RAN controller (Controller/xapp/e2e_ctrl/decide/): policy.c coverage() and degradation(),
stability.c stab_check(), decide.c decide_window() (one move per target DU per window). Same start values
(config.h). Evidence for the copy: test/radio_fuzz.py (against the compiled C code) and test/radio_replay.py (against
the decision logs of the recorded runs).

Not copied: the load rule (policy.c load()). By default it only reports (E2E_LOAD_MOVES=0, S3 result of 5 Dec), so it
never changes a decision. In the xApp log its report replaces the rule and the reason of a STAY row.

Input: snapshot (snapshot.py) with layer "ran". Entity "ue<CU UE ID>", kind "ue", serving "du1" | "du2", metrics
(made by radio_inputs.py):
  s_on_du      seconds on the serving DU
  srv_rsrp     dBm, None = no report yet
  nb_du        neighbour DU of the last report that is not the serving DU, None = none
  nb_rsrp      dBm, None = none
  nb_age_s     age of the last report, None = no report yet
  nb_seq       changes with each new report (policy.c compares the report time nb_t_us)
  ul_snr, ul_mcs   medians on the serving DU, None = no UL traffic data
Pure module: no file, no clock. Time is snap.t.
Decision: dict with ue, action (MOVE | STAY), target (du or ""), cause, rule, reason, blocked_by ("" or the reason why a
MOVE waits), and counting (True: the condition is met, but not yet in enough reports or windows). The caller sends the handover only for action MOVE with blocked_by "".
"""


class RadioMem:
    """Rule memory of one UE (policy.h policy_mem_t, without the load rule)."""
    def __init__(self):
        self.last_seq = None       # nb_seq of the last report that was counted
        self.n_in_row = 0          # new reports in a row with the coverage condition
        self.cand = None           # target DU of that count
        self.last_serving = None
        self.deg_n = 0             # windows in a row with a bad UL, on deg_serving
        self.deg_serving = None
        self.deg_block = None      # DU left by the last degradation move: not a target until deg_block_until
        self.deg_block_until = 0.0

    # the next three: replaced in joint_rules/left_du.py (E2E_NOISE_BLOCK=on)
    def set_block(self, du, t, gap, cfg):
        """The UE leaves du because of its uplink. gap: new DU minus du in dB (not used by the xApp)."""
        self.deg_block, self.deg_block_until = du, t + cfg["deg_block_s"]

    def block_txt(self, left, t):
        return f"block {left:.0f} s"

    def block_left(self, du, t):
        return self.deg_block_until - t if du is not None and du == self.deg_block and t < self.deg_block_until else 0


class RadioStab:
    """Block of a target DU after a failed handover (stability.c). The hold uses s_on_du of the snapshot."""
    def __init__(self):
        self.blocked, self.blocked_until, self.seen_done = None, 0.0, 0.0

    def note_outcome(self, failed, target, t_done, cfg):
        """Result of the last handover; each result (t_done) is used once."""
        if t_done <= self.seen_done:
            return
        self.seen_done = t_done
        if failed:
            self.blocked, self.blocked_until = target, t_done + cfg["ran_fail_block_s"]

    def check(self, snap, e, target, cfg):
        """"" if the move is allowed now, else the reason."""
        p = e.stability.pending
        if p is not None and p.status == "wait":
            return "handover pending"
        if e.metrics["s_on_du"] < cfg["ran_hold_s"]:
            return "hold after serving DU change"
        if target == self.blocked and snap.t < self.blocked_until:
            return "target blocked after failed handover"
        return ""


def _stay(rule, reason, counting=False):
    return {"action": "STAY", "target": "", "cause": "none", "rule": rule, "reason": reason, "counting": counting}


def _move(rule, target, reason):
    return {"action": "MOVE", "target": target, "cause": rule, "rule": rule, "reason": reason}


def _gap(m):
    return 0 if m["nb_du"] is None else round(m["nb_rsrp"] - m["srv_rsrp"])


def coverage(t, e, s, cfg):
    """The neighbour is at least cov_margin_db stronger in cov_reports new reports in a row, the last one not older
    than cov_max_age_s. Counts reports, not windows."""
    m, srv = e.metrics, e.serving
    if srv != s.last_serving:              # our move, a move of the CU, a re-establishment: new count
        s.last_serving, s.n_in_row, s.cand = srv, 0, None
    if m["nb_age_s"] is None or m["srv_rsrp"] is None:
        return _stay("coverage", "no measurement report yet")
    if m["nb_age_s"] > cfg["cov_max_age_s"]:
        s.n_in_row, s.cand = 0, None
        return _stay("coverage", f"last report too old ({m['nb_age_s']:.1f} s)")
    nb = m["nb_du"]
    if m["nb_seq"] != s.last_seq:
        s.last_seq = m["nb_seq"]
        if nb is None or m["nb_rsrp"] - m["srv_rsrp"] < cfg["cov_margin_db"]:
            s.n_in_row, s.cand = 0, None
        elif s.cand == nb:
            s.n_in_row += 1
        else:
            s.cand, s.n_in_row = nb, 1
    if s.cand is not None and s.n_in_row >= cfg["cov_reports"]:
        left = s.block_left(s.cand, t)
        if left > 0:
            return _stay("coverage", f"{s.cand.upper()} {_gap(m):+d} dB but {s.cand.upper()} degraded ({s.block_txt(left, t)})")
        return _move("coverage", s.cand, f"{s.cand.upper()} {_gap(m):+d} dB in {s.n_in_row} new reports")
    if nb is None:
        return _stay("coverage", "no neighbour in the last report")
    return _stay("coverage", f"{nb.upper()} {_gap(m):+d} dB ({s.n_in_row} of {cfg['cov_reports']} reports)", s.n_in_row > 0)


def degradation(t, e, s, cfg):
    """The UL SNR median on the serving DU is below deg_ul_snr_db in deg_windows windows in a row, and the neighbour is
    at most deg_max_gap_db weaker. Returns None if the UL is fine or not known. A MOVE blocks the serving DU as a
    target for deg_block_s (also for coverage): its DL is fine, so coverage would move the UE back."""
    m, srv = e.metrics, e.serving
    if srv != s.deg_serving:
        s.deg_serving, s.deg_n = srv, 0
    snr = m["ul_snr"]
    if snr is None or snr >= cfg["deg_ul_snr_db"]:
        s.deg_n = 0
        return None
    s.deg_n += 1
    txt, nb = f"UL SNR {snr:.1f} dB", m["nb_du"]
    if s.deg_n < cfg["deg_windows"]:
        return _stay("degradation", f"{txt} ({s.deg_n} of {cfg['deg_windows']} windows)", True)
    if nb is None or m["nb_age_s"] is None:
        return _stay("degradation", f"{txt} but no neighbour reported")
    if m["nb_age_s"] > cfg["cov_max_age_s"]:
        return _stay("degradation", f"{txt} but last report too old ({m['nb_age_s']:.1f} s)")
    gap = _gap(m)
    if -gap > cfg["deg_max_gap_db"]:
        return _stay("degradation", f"{txt} but {nb.upper()} {gap:+d} dB (limit -{cfg['deg_max_gap_db']:g})")
    left = s.block_left(nb, t)
    if left > 0:
        return _stay("degradation", f"{txt} but {nb.upper()} degraded ({s.block_txt(left, t)})")
    s.set_block(srv, t, gap, cfg)
    mcs = "nan" if m["ul_mcs"] is None else f"{m['ul_mcs']:.0f}"
    return _move("degradation", nb, f"{txt} MCS {mcs} in {s.deg_n} windows; {nb.upper()} {gap:+d} dB")


def rules(t, e, s, cfg):
    """Coverage first: to lose the cell is the worst case. Then degradation."""
    cov = coverage(t, e, s, cfg)
    if cov["action"] == "MOVE":
        return cov
    return degradation(t, e, s, cfg) or cov


def run(snap, mem, stab, cfg, margins=None):
    """One decision per UE of the snapshot, in its order. mem: UE -> RadioMem, stab: UE -> RadioStab.
    margins: UE -> coverage margin in dB, only for the UEs that do not use cov_margin_db (share_du.py)."""
    out, taken = [], set()
    for u, e in snap.entities.items():
        c = dict(cfg, cov_margin_db=margins[u]) if margins and u in margins else cfg
        d = dict(rules(snap.t, e, mem[u], c), ue=u, blocked_by="")
        if d["action"] == "MOVE":
            d["blocked_by"] = stab[u].check(snap, e, d["target"], cfg)
            if not d["blocked_by"]:
                if d["target"] in taken:
                    d["blocked_by"] = "one move per target DU per window"
                taken.add(d["target"])
        out.append(d)
    return out
