"""Radio inputs of the joint controller (phase 6): reads the two files that the xApp writes each second, also without its
own decisions (E2E_DECIDE not set), and makes the radio snapshot for joint_rules/radio.py.

  ran.csv        (E2E_CSV, output/csv_row.c): values of one window per DU and UE: UL SNR, UL MCS, rates, RSRP of both cells
  ran_state.csv  (output/state_csv.c): serving DU of each UE, seconds on it, number of handovers

The medians of UL SNR and UL MCS are not in these files. RadioState makes them with the rules of the xApp
(state/ue_view.c update_medians, state/median.c): the last 5 windows with traffic (DL + UL >= 0.1 Mbit/s) on the
present DU. The files hold rounded values (SNR 0.1 dB), so a median can differ by up to 0.05 dB from the xApp.
"""
import collections
import statistics

from snapshot import Entity, Point, Snapshot, Stability

MED_WINDOWS = 5          # config.h MED_WINDOWS
ACTIVE_MBPS = 0.1        # config.h ACTIVE_MBPS
PCI_DU = {0: "du1", 1: "du2"}   # physical cell ID of each DU (ran.csv: srv_pci on the serving DU)


class CsvTail:
    """New complete rows of a growing CSV file as dicts."""
    def __init__(self, path):
        self.path, self.pos, self.part, self.cols = path, 0, "", None

    def read(self):
        try:
            with open(self.path, encoding="ascii", errors="replace", newline="") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        lines = (self.part + data).split("\n")
        self.part = lines.pop()
        out = []
        for ln in lines:
            v = ln.rstrip("\r").split(",")
            if self.cols is None:
                self.cols = v
            elif len(v) == len(self.cols):
                out.append(dict(zip(self.cols, v)))
        return out


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class _Ue:
    def __init__(self):
        self.snr = collections.deque(maxlen=MED_WINDOWS)
        self.mcs = collections.deque(maxlen=MED_WINDOWS)
        self.seq, self.nb_t = 0, None


class RadioState:
    """History per UE (medians, count of the measurement reports)."""
    def __init__(self, pci_du=None):
        self.ue, self.pci_du = {}, pci_du or PCI_DU

    def window(self, t, ran_rows, state_rows):
        """Rows of one second t of both files. Returns (metrics per UE, serving DU per UE, set of UEs that are new to
        the xApp: the caller starts new rule memories for them, as decide.c mem_release_gone)."""
        met, serving, new = {}, {}, set()
        for s in state_rows:
            uid, du = s["cu_ue_id"], s["du"]
            r = next((x for x in ran_rows if x["cu_ue_id"] == uid and x["du"] == du and x["rnti"] == s["rnti"]), None)
            if r is None:
                continue
            u, s_on = f"ue{uid}", int(s["s_on_du"])
            if u not in self.ue or (s_on == 1 and int(s["ho_count"]) == 0):
                self.ue[u] = _Ue()
                new.add(u)
            h = self.ue[u]
            if s_on == 1:                    # radio values belong to the old cell (ue_view.c clear_radio)
                h.snr.clear()
                h.mcs.clear()
            snr, mcs = _num(r["pusch_snr"]), _num(r["ul_mcs"])
            if snr is not None and (_num(r["dl_mbps"]) or 0) + (_num(r["ul_mbps"]) or 0) >= ACTIVE_MBPS:
                h.snr.append(snr)
                h.mcs.append(mcs)
            age = _num(r["nb_age_ms"])
            if age is not None:
                nb_t = t - age / 1000
                # n_meas_cu = reports in this window; the time catches a report of a window without a row
                if int(r["n_meas_cu"]) > 0 or h.nb_t is None or abs(nb_t - h.nb_t) > 0.1:
                    h.seq += 1
                h.nb_t = nb_t
            nb = self.pci_du.get(int(r["nb_pci"])) if r["nb_pci"] else None
            if nb == f"du{du}":              # report from before a handover: the neighbour is the serving DU now
                nb = None
            serving[u] = f"du{du}"
            met[u] = {"s_on_du": s_on, "srv_rsrp": _num(r["srv_rsrp_dbm"]), "nb_du": nb,
                      "nb_rsrp": None if nb is None else _num(r["nb_rsrp_dbm"]),
                      "nb_age_s": None if age is None else age / 1000, "nb_seq": h.seq,
                      "ul_snr": statistics.median(h.snr) if h.snr else None,
                      "ul_snr_last": h.snr[-1] if h.snr else None,      # only for fast_psa (joint.py)
                      "ul_snr_drop3": h.snr[-4] - h.snr[-1] if len(h.snr) >= 4 else None,   # E2E_LATE_SNR_FAST (late.py)
                      "ul_snr_raw": snr,      # also without traffic (handover.py ue2_bad). A lost link can keep its last
                      # value for 30 s or more: the DU keeps the UE until its UL failure timer ends, and pusch_pc.avg_snr
                      # changes only with a received PUSCH (OAI gNB_scheduler_primitives.c nr_mac_signal_dtx; lab 15 Dec)
                      "ul_mbps_raw": _num(r["ul_mbps"]),     # 0 with a lost uplink (handover.py ue2_bad)
                      "ul_mcs": statistics.median(h.mcs) if h.mcs else None}
        return met, serving, new


class RadioTail:
    """Both files together: read() returns the complete seconds since the last call, oldest first, as (t, ran rows,
    state rows). The xApp writes the rows of ran.csv first (loop/tick.c close_window), so a second is complete when its
    state rows are there."""
    def __init__(self, ran_csv, state_csv):
        self.ran, self.state, self.rows = CsvTail(ran_csv), CsvTail(state_csv), {}

    def read(self):
        st = {}
        for s in self.state.read():          # state first: then its ran rows are in the file for sure
            st.setdefault(int(s["t_unix"]), []).append(s)
        for r in self.ran.read():
            self.rows.setdefault(int(r["t_unix"]), []).append(r)
        out = [(t, self.rows.get(t, []), st[t]) for t in sorted(st)]
        if out:
            self.rows = {t: r for t, r in self.rows.items() if t > out[-1][0]}
        return out


def snapshot(t, met, serving, pending):
    """Radio snapshot in the common format. pending: UE -> snapshot.Pending or None."""
    ents = {u: Entity(id=u, kind="ue", owner=u, serving=serving[u], targets=("du1", "du2"), metrics=met[u],
                      stability=Stability(pending=pending.get(u))) for u in sorted(met)}
    return Snapshot(t=float(t), layer="ran", entities=ents,
                    points={d: Point(d, "ran", {}) for d in ("du1", "du2")}, ref=None)
