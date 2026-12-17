"""ML advice for the joint controller (mode joint-ml, E2E_ML_ADVICE=on, Ali 16 Dec 2026).

The advisor (ML/live/shadow.py --advice, started by Joint/exp/joint-run.sh) writes one row per UE and second to
<run>/ml_advice.csv: sec (unix second), ue (1 = UE1, 2 = UE2), alarm (1 = the UE is probably bad in the next 3 s),
cause (none, radio, core, both), p_a, t_done (unix time when the row was written). It forecasts second T at T + 0.2 s.
The controller decides at about T + 0.3 s and uses only the row of its own second that was written before the decision.
A late row, a missing file or a stopped advisor: no warning, the rules are those of joint-new.

Two rules use the warning of UE2 (the advice changes nothing else):
  late handover (late.py): a warning with cause radio or both replaces condition 1 (the UL share), and 1 window is enough.
  C1 (core_rules.py ue2): a warning with cause core or both makes 1 window enough. The C1 condition and the slow echo of
      PSA-A must still be true. With cause core, the radio check of E2E_FAST_PSA (handover.py fast_guard) is not done.
The ML model sees only values the controller has at that second (notes/phase7-ml.md)."""
import csv
import math
import os

RADIO = ("radio", "both")
CORE = ("core", "both")


class Advice:
    """Reads ml_advice.csv as it grows. rows: (sec, ue) -> (alarm, cause, t_done)."""

    def __init__(self, path):
        self.path, self.pos, self.head, self.part, self.rows = path, 0, None, "", {}

    def read(self):
        try:
            with open(self.path, newline="") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except OSError:
            return
        if not data:
            return
        text = self.part + data
        lines = text.split("\n")
        self.part = lines.pop()              # a line without its end is read the next time
        for line in lines:
            if not line.strip():
                continue
            if self.head is None:
                self.head = next(csv.reader([line]))
                continue
            r = dict(zip(self.head, next(csv.reader([line]))))
            try:
                self.rows[(int(r["sec"]), int(r["ue"]))] = (int(r["alarm"]), r["cause"], float(r["t_done"]))
            except (KeyError, ValueError):
                continue

    def warn(self, ue, t, causes):
        """The cause of the warning of UE ue for the second of time t, if it is in causes and was written before t; else ""."""
        a = self.rows.get((math.floor(t), ue))
        if a is None or a[0] != 1 or a[2] > t or a[1] not in causes:
            return ""
        return a[1]


class _Off:
    def read(self):
        pass

    def warn(self, ue, t, causes):
        return ""


current = _Off()      # set by joint_ctrl.py with E2E_ML_ADVICE=on; the rules ask current.warn()


def start(cfg, run):
    """With cfg["ml_advice"] == "on": reads E2E_ML_FILE (default <run>/ml_advice.csv)."""
    global current
    current = Advice(os.environ.get("E2E_ML_FILE") or os.path.join(run, "ml_advice.csv")) if cfg["ml_advice"] == "on" else _Off()
    return current
