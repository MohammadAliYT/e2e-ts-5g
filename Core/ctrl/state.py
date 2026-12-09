"""State of the core controller (phase 5, Stage 5): what the controller knows about the paths and the flows, kept
from window to window. Equivalent of Controller/xapp/e2e_ctrl/state/ (RAN controller).

PacketHistory: the packets of one irtt flow of the last 60 s (records of inputs.IrttTail.read), for the sliding
windows of the rules (C1: robot UL minimum over 5 s; C4: probe over 5 s).
CounterHistory: the counter values per window of the last 60 s, for the sliding window of C2 (camera, 3 s).
Reference: calibration of the minimum rules (notes/phase5-stage5-core-ctrl.md section 8): the fastest UL and DL
one-way delay of the robot and of the probe from t0 to t0 + cal_s. At the end of the calibration it writes one line
to the output (input of check V14, Core/exp/lib/v14_cal.py).
Serving: the exit (serving point) of each flow, "a" (PSA-A, default) or "b" (PSA-B, open TI subscription); set from
the results of act.py.
"""
import collections

HIST_S = 60   # s of packets kept


class PacketHistory:
    def __init__(self):
        # (read time, UL in deadline, DL in deadline, UL one-way ms, DL one-way ms); a lost packet: (t, False, False,
        # None, None)
        self.hist = collections.deque()

    def add(self, records, now):
        self.hist.extend(records)
        while self.hist and self.hist[0][0] < now - HIST_S:
            self.hist.popleft()

    def share_since(self, t_from):
        """Packets read after t_from: (n, UL share %, DL share %) within the deadline of the read; a lost packet
        counts as a miss. (0, None, None) if there is none. Input of rule C4 (share rule)."""
        h = [x for x in self.hist if x[0] > t_from]
        if not h:
            return 0, None, None
        return len(h), 100.0 * sum(x[1] for x in h) / len(h), 100.0 * sum(x[2] for x in h) / len(h)

    def min_since(self, t_from):
        """Packets read after t_from: (n, UL minimum ms, DL minimum ms) of the one-way delays (the fastest packet; a
        lost packet counts in n only). (0, None, None) if there is none. Input of the minimum rules (C1: robot UL;
        C4: probe)."""
        h = [x for x in self.hist if x[0] > t_from]
        ul = [x[3] for x in h if x[3] is not None]
        dl = [x[4] for x in h if x[4] is not None]
        return len(h), min(ul, default=None), min(dl, default=None)


def _v(x):
    return "-" if x is None else f"{x:.3f}"


class Reference:
    """Fastest UL and DL one-way delay and sequence range of the robot ("rob") and probe ("prb") replies read until
    cal_end. value = None during the calibration, then dict rob_ul, rob_dl, prb_ul, prb_dl (ms or None)."""
    def __init__(self, cal_end, window_s):
        self.cal_end, self.window_s = cal_end, window_s
        self.cal = {f: {"ul": None, "dl": None, "lo": None, "hi": None} for f in ("rob", "prb")}
        self.value = None

    def update(self, t, stats):
        """stats: "rob" and "prb" -> window statistics of inputs.IrttTail.read. Returns the reference or None."""
        if self.value is None and t < self.cal_end + self.window_s / 2:   # the read just after cal_end has the last packets
            for f in ("rob", "prb"):
                x, c = stats[f], self.cal[f]
                for dr in ("ul", "dl"):
                    v = x[dr + "_min"]
                    if v is not None:
                        c[dr] = v if c[dr] is None else min(c[dr], v)
                if x["seq_lo"] is not None:
                    c["lo"] = x["seq_lo"] if c["lo"] is None else min(c["lo"], x["seq_lo"])
                    c["hi"] = x["seq_hi"] if c["hi"] is None else max(c["hi"], x["seq_hi"])
        elif self.value is None:
            c = self.cal
            self.value = {"rob_ul": c["rob"]["ul"], "rob_dl": c["rob"]["dl"],
                          "prb_ul": c["prb"]["ul"], "prb_dl": c["prb"]["dl"]}
            print("core_ctrl: calibration " + " ".join(
                f"{f}_seq={c[f]['lo']}-{c[f]['hi']} {f}_ul={_v(c[f]['ul'])} {f}_dl={_v(c[f]['dl'])}"
                for f in ("rob", "prb")), flush=True)
        return self.value


class CounterHistory:
    """Packets per window of each counter column (inputs.Counters.read) of the last HIST_S, for the sliding window
    of rule C2 (camera packets into each PSA and at the DN)."""
    def __init__(self):
        self.hist = collections.deque()   # (read time, dict column -> packets or None)

    def add(self, t, counts):
        self.hist.append((t, counts))
        while self.hist and self.hist[0][0] < t - HIST_S:
            self.hist.popleft()

    def pair_since(self, t_from, ca, cb):
        """Sums of the columns ca and cb over the windows read after t_from in which both are known (a window with an
        unknown value, None, is left out on both sides). (None, None) if there is no such window."""
        w = [(c.get(ca), c.get(cb)) for t, c in self.hist if t > t_from]
        w = [(a, b) for a, b in w if a is not None and b is not None]
        if not w:
            return None, None
        return sum(a for a, _ in w), sum(b for _, b in w)


class State:
    def __init__(self, flows, cal_end, window_s):
        self.hist = {"rob": PacketHistory(), "prb": PacketHistory()}
        self.cnt = CounterHistory()
        self.ref = Reference(cal_end, window_s)
        self.serving = {f: "a" for f in flows}
