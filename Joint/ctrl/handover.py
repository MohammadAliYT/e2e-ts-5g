"""Radio part of the joint controller (phase 6): input, rules, command and log of the handovers. The order of handovers and
PSA changes is in joint_rules/order.py.

Input:    ran.csv and ran_state.csv of the xApp in the run folder (radio_inputs.py). The xApp runs without its own decisions
          (E2E_DECIDE not set).
Command:  "ho <CU UE ID> <DU number>" to the command pipe of the xApp (Controller/xapp/e2e_ctrl/act/cmd_fifo.h; E2E_CMD, default
          /tmp/e2e_ctrl.cmd). The xApp runs the commands at its next full second (loop/tick.c).
Result:   confirmed when ran_state.csv shows the UE on the target DU; failed after ran_confirm_s (as HO_CONFIRM_S of the
          xApp). A failed handover, or a pipe that does not work, blocks the target DU for ran_fail_block_s.
Log:      ran_decide.csv, one row per UE and second, with the column names of the decision log of the xApp
          (decide/decision_log.c), so that the evaluation is the same in all modes.
Without new rows of the xApp there are no radio decisions, and the PSA changes go on.
"""
import csv
import errno
import os

import radio_inputs
from joint_rules import late
from joint_rules import left_du
from joint_rules import ml_advice
from joint_rules import order
from joint_rules import radio
from joint_rules import share_du
from snapshot import Pending

CMD_DEFAULT = "/tmp/e2e_ctrl.cmd"
COLUMNS = ["t_unix", "t_ctrl", "cu_ue_id", "du", "s_on_du", "srv_rsrp_dbm", "nb_du", "nb_rsrp_dbm", "nb_age_ms", "n_reports",
           "ul_mcs_med", "ul_snr_med", "policy", "target_du", "cause", "rule", "reason", "blocked_by", "action", "sent",
           "ho_state", "noise_du1", "noise_du2"]     # noise: noise.py, only here
LOST_S = 1      # s without a row of UE2 while UE1 has rows: the link of UE2 is lost. Not 2: C3 moves after 2 windows
                # (c3_windows), and the last row before a sudden loss can still have a good UL SNR, so RADIO_C3 came 1 s late
                # (joint-story-joint-new-20261215-062704, 15 Dec). 106 joint-new runs had no missing second of UE2 without a lost link


class Pipe:
    """Handover commands to the xApp and their results."""
    def __init__(self, path):
        self.path, self.req, self.state = path, {}, {}   # req: UE -> (target, time); state: UE -> text for the log

    def send(self, ue, target, t):
        line = f"ho {ue[2:]} {target[2:]}\n".encode()
        try:   # not blocking: without a reader (xApp gone) the open fails with ENXIO
            fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK | os.O_APPEND)
        except OSError as e:
            print(f"joint_ctrl: handover {ue} -> {target}: {self.path}: {errno.errorcode.get(e.errno, e.errno)}", flush=True)
            return False
        try:
            ok = os.write(fd, line) == len(line)
        except OSError:
            ok = False
        os.close(fd)
        if ok:
            self.req[ue], self.state[ue] = (target, t), "pending"
        return ok

    def check(self, ue, serving, t, confirm_s):
        """Result of the running handover of the UE: None (none), or Pending with status wait, confirmed or failed.
        serving: DU of the UE in the newest row, None = no row."""
        if ue not in self.req:
            return None
        target, t_req = self.req[ue]
        if serving == target:
            st = "confirmed"
        elif t - t_req > confirm_s:
            st = "failed"
        else:
            return Pending("MOVE", t_req, "wait")
        del self.req[ue]
        self.state[ue] = "confirmed" if st == "confirmed" else "not_confirmed"
        return Pending("MOVE", t_req, st)


class Radio:
    def __init__(self, run, cfg, noise):
        self.cfg, self.noise = cfg, noise
        self.ue2_snr, self.ue2_ul, self.ue2_t = None, None, None    # UL SNR, UL Mbit/s and second of the last row of UE2
        self.tail = radio_inputs.RadioTail(os.path.join(run, "ran.csv"), os.path.join(run, "ran_state.csv"))
        self.state, self.mem, self.stab = radio_inputs.RadioState(), {}, {}
        self.pipe = Pipe(os.environ.get("E2E_CMD") or CMD_DEFAULT)
        self.late = late.LateMem()      # early handover of UE2 (joint_rules/late.py)
        self.sec = None     # newest second of the xApp
        self.rows = []      # (second, snapshot, decisions) of this window
        self.f = open(os.path.join(run, "ran_decide.csv"), "w", newline="", encoding="ascii")
        names = {"ran_hold_s": "hold_s", "ran_fail_block_s": "fail_block_s", "ran_confirm_s": "confirm_s"}
        self.f.write("# joint controller: radio decisions\n# settings: "
                     + " ".join(f"{names.get(k, k)}={cfg[k]:g}" for k in cfg["radio_names"]) + " load=0 load_moves=0"
                     + f" early_ho={cfg['early_ho']} noise_block={cfg['noise_block']} share_du={cfg['share_du']}\n")
        self.w = csv.writer(self.f)
        self.w.writerow(COLUMNS)

    def read(self, t):
        """New seconds of the xApp: radio state, results of the running handovers, radio rules. Returns the UEs whose
        handover ended in this window (confirmed or failed)."""
        self.rows, done = [], set()
        for sec, ran, st in self.tail.read():
            met, serving, new = self.state.window(sec, ran, st)
            for u in new:
                self.mem[u], self.stab[u] = self._new_mem(), radio.RadioStab()
            pend = {u: self._result(u, serving[u], t, done) for u in met}
            snap = radio_inputs.snapshot(sec, met, serving, pend)
            if "ue2" in met:
                self.ue2_snr, self.ue2_ul, self.ue2_t = met["ue2"]["ul_snr_raw"], met["ue2"]["ul_mbps_raw"], sec
            share = share_du.margins(snap, self.cfg) if self.cfg["share_du"] == "on" else None
            self.sec = sec
            for m in self.mem.values():
                m.block_left(m.deg_block, sec)      # each second: the block can end also when no rule asks for that DU
            self.rows.append((sec, snap, radio.run(snap, self.mem, self.stab, self.cfg, share)))
        for u in list(self.pipe.req):       # a UE without rows: only the time limit counts
            self._result(u, None, t, done)
        return done

    def _new_mem(self):
        return left_du.LeftDuMem(self.noise, self.cfg) if self.cfg["noise_block"] == "on" else radio.RadioMem()

    def ue2_bad(self):
        """Text if the radio of UE2 can be the cause of missing packets, else "". Without rows of the xApp at all: ""."""
        if self.ue2_t is not None and self.sec - self.ue2_t >= LOST_S:
            return f"no radio link of UE2 for {self.sec - self.ue2_t} s"
        # UE2 sends one packet each 10 ms, so a window without UL data means a lost uplink. Its SNR can stay at the last
        # good value (radio_inputs.py ul_snr_raw). Lab test c3-link-lost of 15 Dec: 0 UL Mbit/s at each wrong C3 move.
        if self.ue2_ul == 0:
            return "no UL data of UE2 in the last second"
        if self.ue2_snr is not None and self.ue2_snr < self.cfg["deg_ul_snr_db"]:
            return f"last UL SNR of UE2 {self.ue2_snr:.1f} dB"
        return ""

    def _result(self, u, serving, t, done):
        target = self.pipe.req.get(u, ("",))[0]
        p = self.pipe.check(u, serving, t, self.cfg["ran_confirm_s"])
        if p is not None and p.status != "wait":
            done.add(u)
            if u in self.stab:
                self.stab[u].note_outcome(p.status == "failed", target, t, self.cfg)
        return p

    def _early(self, ds, core_snap):
        """Early handover (E2E_EARLY_HO=on): replaces a STAY of the radio rules for UE2 in the newest second."""
        snap = self.rows[-1][1]
        if self.cfg["early_ho"] != "on" or "ue2" not in snap.entities:
            return ds
        e = snap.entities["ue2"]
        d = late.run(core_snap, e, self.late, self.mem["ue2"], self.cfg)
        if d is None:
            return ds
        d = dict(d, ue="ue2", blocked_by="")
        if d["action"] == "MOVE":
            d["blocked_by"] = self.stab["ue2"].check(snap, e, d["target"], self.cfg)
            if any(x["target"] == d["target"] and x["action"] == "MOVE" and not x["blocked_by"] for x in ds if x["ue"] != "ue2"):
                d["blocked_by"] = d["blocked_by"] or "one move per target DU per window"
        return [d if x["ue"] == "ue2" and x["action"] == "STAY" else x for x in ds]

    def fast_guard(self, core, held, c1_streak, t=None):
        """fast_psa: C1 moves after 2 windows only if the radio of UE2 is good now. If not, it needs 3 windows as before: the
        radio rules use a median of 5 s and need that time to ask for the handover, which goes first (test 7).
        Not with a warning of the ML advisor with cause core (E2E_ML_ADVICE=on): the model says the radio is not a cause."""
        snap = self.rows[-1][1] if self.rows else None
        e = snap.entities.get("ue2") if snap else None
        snr = e.metrics.get("ul_snr_last") if e else None
        if self.cfg["fast_psa"] != "on" or snr is None or snr >= self.cfg["early_snr_db"]:
            return core
        if t is not None and ml_advice.current.warn(2, t, ("core",)):
            return core
        n = self.cfg["c1_windows_no_echo"]
        return [held(d, f"UL SNR of UE2 {snr:.1f} dB: the radio may be a cause, {n} windows") if d["flow"] == "rob"
                and d["action"] == "MOVE" and d["rule"] == "C1" and c1_streak < n else d for d in core]

    def step(self, core, core_pending, t, held, core_snap, c1_streak=0):
        """Order of the moves of this window, then the handover command. Returns the core decisions."""
        last = self._early(self.rows[-1][2], core_snap) if self.rows else []
        core = self.fast_guard(core, held, c1_streak, t)
        core, last = order.run(core, last, core_pending, set(self.pipe.req), self.cfg["rank"], held)
        for d in last:
            d["sent"] = False
            if d["action"] == "MOVE" and not d["blocked_by"]:
                d["sent"] = self.pipe.send(d["ue"], d["target"], t)
                if not d["sent"]:
                    d["blocked_by"] = "command pipe of the xApp does not work"
                    self.stab[d["ue"]].note_outcome(True, d["target"], t, self.cfg)
        for i, (sec, snap, ds) in enumerate(self.rows):
            for d in last if i == len(self.rows) - 1 else ds:
                self._log(sec, t, snap.entities[d["ue"]], d)
        self.f.flush()
        return core

    def _log(self, sec, t, e, d):
        m, n = e.metrics, lambda v, f: "" if v is None else format(v, f)
        move = d["action"] == "MOVE" and not d["blocked_by"]
        self.w.writerow([sec, f"{t:.3f}", e.id[2:], e.serving[2:], m["s_on_du"], n(m["srv_rsrp"], ".0f"),
                         (m["nb_du"] or "")[2:], n(m["nb_rsrp"], ".0f"),
                         "" if m["nb_age_s"] is None else round(m["nb_age_s"] * 1000), m["nb_seq"], n(m["ul_mcs"], ".1f"),
                         n(m["ul_snr"], ".3f"), d["action"], d["target"][2:], d["cause"], d["rule"], d["reason"],
                         d["blocked_by"], "MOVE" if move else "STAY", int(d.get("sent", False)),
                         self.pipe.state.get(e.id, "none"), *(n(self.noise.now(x, t), ".1f") for x in ("du1", "du2"))])

    def close(self):
        self.f.close()
