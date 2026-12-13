"""Uplink noise of both DUs for the joint controller (E2E_NOISE_BLOCK; joint_rules/left_du.py).

Input: nrL1_stats.log of each DU. OAI writes it about once per second (upstream/oai/executables/nr-gnb.c
nrL1_stats_thread). Value: "PRACH I0", the energy in the random access slots without a preamble
(openair1/SCHED_NR/nr_prach_procedures.c), smoothed by OAI. The DU measures it also when it has no UE.
Not avg_I0 of the same file: the uplink of UE2 in the other cell (same channel) raises it. Test 1 of 13 Dec 2026, DU2 without
noise and without a UE: avg_I0 34 dB (24 dB before), PRACH I0 7.4 dB. Measured in radio-then-core, 13 Dec: PRACH I0 of DU2 7 dB
without noise, 24 dB at -56 dBFS, 30.5 dB at -50 dBFS, 35 dB at -46 dBFS."""
import os
import re
import statistics

DUS = ("du1", "du2")
MAX_AGE_S = 5      # an older file does not count (DU gone)
_VALUE = re.compile(r"PRACH I0 = (-?\d+(?:\.\d+)?) dB")


class Noise:
    def __init__(self, folder, t0, cal_end):
        self.folder, self.t0, self.cal_end = folder, t0, cal_end
        self.last, self.cal = dict.fromkeys(DUS), {d: [] for d in DUS}     # last: (time of the file, dB)

    def read(self, t):
        for d in DUS:
            path = os.path.join(self.folder, d, "nrL1_stats.log")
            try:
                with open(path, encoding="ascii", errors="replace") as f:
                    m, t_file = _VALUE.search(f.read(8192)), os.fstat(f.fileno()).st_mtime
            except OSError:
                continue
            if m:               # else: the DU writes the file at this moment; the last value stays
                self.last[d] = (t_file, float(m.group(1)))
                if self.t0 <= t < self.cal_end:
                    self.cal[d].append(float(m.group(1)))

    def now(self, du, t):
        """dB, None = no value that is recent."""
        v = self.last.get(du)
        return None if v is None or t - v[0] > MAX_AGE_S else v[1]

    def quiet(self, du):
        """Median of the first seconds of the run (as the references of the core rules), None = no value."""
        return statistics.median(self.cal[du]) if self.cal.get(du) else None
