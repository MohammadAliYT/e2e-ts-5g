#!/usr/bin/env python3
"""Closed-loop simulation of the joint controller (no lab): the real joint_ctrl.main() (joint_ctrl.py), with a simulated
clock, files, xApp and NEF. The commands of the controller change the simulated network, and the network changes the files
that the controller reads. Each case is one of the 10 tests of notes/phase6-joint-controller.md section 4.

It checks the LOGIC (which moves, in which order, how many). The network is a simple model, not the lab:
  UE2: 100 packets/s, UL 2 to 8 ms, DL 2 to 4 ms; UL + 4 to 10 ms if its UL SNR is below 13 dB; + N9 delay on PSA-A; + 60 ms in a full PSA
  radio: UL SNR 28 dB, or the value of the event; a UE1 upload in the same cell as a weak UE2 is not modelled
  handover: at the next full second of the xApp, 0.2 s without traffic; PSA change: 0.3 s after the answer of the NEF
--new-rules: the rules of E2E_EARLY_HO, E2E_FAST_PSA, E2E_ECHO_RETURN, E2E_NOISE_BLOCK, E2E_RADIO_C3, E2E_SHARE_DU and E2E_TARGET_CHECK: each case
with the rule on and off, then the 18 cases with all seven on.
--check-the-check: the same cases with one part of the controller switched off must fail (else the simulation sees nothing).
Usage: python3 -I -B Joint/ctrl/test/sim_joint.py [-v] [case ...]     Exit code 0: each case as expected."""
import csv
import io
import json
import os
import random
import re
import sys
import tempfile
import time
import urllib.request

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "..", "Core", "ctrl"), os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import handover     # noqa: E402
import joint_ctrl   # noqa: E402

T0 = 1_800_000_000.37
RAN_COLS = ("t_unix,du,rnti,cu_ue_id,dl_mbps,ul_mbps,ul_mcs,pusch_snr,srv_rsrp_dbm,nb_pci,nb_rsrp_dbm,nb_age_ms,"
            "n_meas_cu").split(",")
STATE_COLS = "t_unix,cu_ue_id,du,rnti,ho_count,s_on_du".split(",")
CNT = "t rob_ul_a rob_ul_b rob_dl_a rob_dl_b cam_ul_a cam_ul_b cam_dl_a cam_dl_b cam_psa_a cam_psa_b".split()

# case -> (events [(s, name, value)], end s, expected moves in order, text of the test)
# events: snr<u><d> UL SNR of UE u on DU d; rsrp<u><d>; n9 ms on PSA-A; cap_a, cap_b packets/s of UE1 that pass; cam packets/s;
#         dead_a PSA-A sends nothing; ho_fail the next handovers do nothing; pipe 0 = xApp pipe gone; echo 0 = no echo rows
CASES = {
    "1-ue2-walks": ([(30, "rsrp22", -60)], 90, ["UE2 DU1 coverage"], "handover only"),
    "1-ue1-walks": ([(30, "rsrp11", -60)], 90, ["UE1 DU2 coverage"], "handover only"),
    "2-uplink-breaks": ([(30, "i02", 30), (30, "snr22", 12), (35, "snr22", 9)], 110, ["UE2 DU1 degradation"], "handover only"),
    "3-psa-a-slow": ([(30, "n9", 10), (70, "n9", 0)], 110, ["UE2 PSA-B C1", "UE2 PSA-A C4"], "UE2 changes the PSA only"),
    "4-psa-a-full": ([(30, "cap_a", 250)], 70, ["UE1 PSA-B C2"], "UE1 changes the PSA only"),
    "5-radio-then-core": ([(30, "i02", 30), (30, "snr22", 12), (40, "snr22", 9), (60, "n9", 10)], 100, ["UE2 DU1 degradation", "UE2 PSA-B C1"],
                          "handover, then PSA change"),
    "6-core-then-radio": ([(30, "n9", 10), (60, "snr22", 9)], 100, ["UE2 PSA-B C1", "UE2 DU1 degradation"],
                          "PSA change, then handover; UE2 keeps PSA-B"),
    "7-both-at-once": ([(30, "snr22", 5), (30, "n9", 10)], 80, ["UE2 DU1 degradation", "UE2 PSA-B C1"],
                       "handover first, then PSA change"),
    "8-core-in-handover": ([(30, "rsrp22", -60), (31.5, "n9", 10)], 80, ["UE2 DU1 coverage", "UE2 PSA-B C1"],
                           "the handover ends, then one PSA change"),
    "8-load-in-handover": ([(30, "rsrp22", -60), (30.8, "cap_a", 250)], 80, ["UE2 DU1 coverage", "UE1 PSA-B C2"],
                           "the handover of UE2 ends, then UE1 changes the PSA"),
    "9-ue1-walks-psa-full": ([(30, "rsrp11", -60), (30, "cap_a", 250)], 80, {"UE1 DU2 coverage", "UE1 PSA-B C2"},
                             "both moves for UE1, one at a time, UE2 stays"),
    "10-ue1-fills-psa": ([(30, "cam", 900), (30, "cap_a", 500)], 70, ["UE1 PSA-B C2"], "PSA change only"),
    "x-radio-bad-no-better-cell": ([(30, "rsrp21", -60), (32, "snr22", 9)], 80, [], "bad radio, no better cell: no move"),
    "x-no-better-cell-core-slow": ([(30, "rsrp21", -60), (32, "snr22", 9), (45, "n9", 10)], 80, ["UE2 PSA-B C1"],
                                   "bad radio, no better cell, PSA-A slow: PSA change"),
    "x-handover-fails": ([(29, "ho_fail", 1), (30, "snr22", 9), (60, "n9", 10)], 100,
                         ["UE2 DU1 degradation", "UE2 PSA-B C1"], "failed handover: block; the PSA change still works"),
    "x-xapp-pipe-gone": ([(29, "pipe", 0), (30, "snr22", 9), (50, "n9", 10)], 80, ["UE2 PSA-B C1"],
                         "no handover possible; the PSA change still works"),
    "x-psa-a-dead": ([(30, "dead_a", 1)], 60, ["UE2 PSA-B C3", "UE1 PSA-B C2"],
                     "PSA-A broken: C3 does not wait for the echo; then UE1 leaves too"),
    "x-no-echo": ([(1, "echo", 0), (30, "n9", 10)], 60, ["UE2 PSA-B C1"], "no echo data: C1 decides alone"),
}


EARLY, FAST, RETURN = {"E2E_EARLY_HO": "on"}, {"E2E_FAST_PSA": "on"}, {"E2E_ECHO_RETURN": "on"}
NOISE, RC3 = {"E2E_NOISE_BLOCK": "on"}, {"E2E_RADIO_C3": "on"}
SHARE, TARGET = {"E2E_SHARE_DU": "on"}, {"E2E_TARGET_CHECK": "on"}
OUT, BACK = "UE2 DU1 degradation", "UE2 DU2 coverage"
# case -> (events, end s, switch, expected moves with the rule on, with the rule off (None: anything else than on), text). late: UE2 is late below this UL SNR
NEW = {
    "early-weak-radio": ([(30, "snr22", 12)], 70, EARLY, ["UE2 DU1 late"], [], "UE2 late, SNR above 10 dB: handover"),
    "early-not-late": ([(1, "late", 0), (30, "snr22", 12)], 70, EARLY, [], [], "weak radio, but UE2 on time: no handover"),
    "early-strong-radio": ([(1, "late", 40)], 70, EARLY, [], [], "UE2 late with a good SNR: no handover"),
    "early-core-slow": ([(30, "snr22", 12), (30, "n9", 10)], 80, EARLY, ["UE2 PSA-B C1", "UE2 DU1 late"], ["UE2 PSA-B C1"],
                        "radio weak and echo slow: PSA change, then handover"),
    "early-no-better-cell": ([(30, "rsrp21", -60), (31, "snr22", 12)], 70, EARLY, [], [], "no usable cell: no handover"),
    "early-no-echo": ([(1, "echo", 0), (30, "snr22", 12)], 45, EARLY, ["UE2 PSA-B C1"], ["UE2 PSA-B C1"],
                      "no echo data: no early handover, C1 as before"),
    "fast-psa-a-slow": ([(30, "n9", 10)], 60, FAST, ["UE2 PSA-B C1"], ["UE2 PSA-B C1"], "1 s earlier"),
    "fast-psa-a-full": ([(30, "cap_a", 250)], 60, FAST, ["UE1 PSA-B C2"], ["UE1 PSA-B C2"], "UE1 moves, not UE2; 1 s or more earlier"),
    "return-weak-radio": ([(1, "late", 0), (30, "n9", 10), (40, "rsrp21", -60), (45, "late", 13), (45, "snr22", 12), (60, "n9", 0)], 100,
                          RETURN, ["UE2 PSA-B C1", "UE2 PSA-A C4"], ["UE2 PSA-B C1"], "UE2 returns although the radio is weak"),
    "return-still-slow": ([(30, "n9", 10)], 90, RETURN, ["UE2 PSA-B C1"], ["UE2 PSA-B C1"], "PSA-A still slow: no return"),
    # i02: PRACH I0 of DU2 (7 dB = quiet, 30 dB = noise of -50 dBFS); l1 0: the DUs write no noise
    "noise-ends": ([(30, "snr22", 8), (30, "i02", 30), (60, "snr22", 28), (60, "i02", 7)], 110, NOISE, [OUT, BACK], [OUT],
                   "UE2 goes back when the noise is gone"),
    "noise-stays": ([(30, "snr22", 8), (30, "i02", 30)], 290, NOISE, [OUT], [OUT], "noise stays: UE2 does not go back"),
    "noise-lower-but-there": ([(30, "snr22", 8), (30, "i02", 30), (60, "i02", 26)], 200, NOISE, [OUT], [OUT], "4 dB lower: not enough"),
    "noise-comes-back": ([(30, "snr22", 8), (30, "i02", 30), (60, "i02", 7), (63, "i02", 30)], 200, NOISE, [OUT], [OUT],
                         "3 s without noise: not enough"),
    "noise-no-data": ([(1, "l1", 0), (30, "snr22", 8), (60, "snr22", 28)], 130, NOISE, [OUT, BACK], [OUT], "no noise data: timer 60 s"),
    "noise-no-data-still-bad": ([(1, "l1", 0), (30, "snr22", 8)], 290, NOISE, [OUT, BACK] * 2 + [OUT], [OUT],
                                "no noise data, uplink still bad: the timer doubles, 60 s, 120 s"),
    "noise-new-cell-stronger": ([(30, "rsrp21", -42), (30, "rsrp22", -43), (30, "snr22", 8), (60, "snr22", 28), (60, "rsrp21", -51),
                                 (60, "rsrp22", -41)], 100, NOISE, [OUT, BACK], [OUT], "walk: the new cell was stronger, no block"),
    # Joint/exp/scenarios/joint-story.txt with all rules; UL SNR and noise of DU2 as in t2-uplink-breaks of 13 Dec 19:55
    "joint-story": ([(1, "cochan", 1), (20, "rsrp11", -41), (20, "rsrp12", -47), (23, "rsrp11", -41), (23, "rsrp12", -44), (26, "rsrp11", -41), (26, "rsrp12", -41), (29, "rsrp11", -43), (29, "rsrp12", -41), (32, "rsrp11", -45), (32, "rsrp12", -41), (35, "rsrp11", -47), (35, "rsrp12", -41),
                     (50, "cap_a", 250), (90, "cap_a", 1000000),
                     (60, "rsrp11", -45), (60, "rsrp12", -41), (63, "rsrp11", -43), (63, "rsrp12", -41), (66, "rsrp11", -41), (66, "rsrp12", -41), (69, "rsrp11", -41), (69, "rsrp12", -43), (72, "rsrp11", -41), (72, "rsrp12", -45), (75, "rsrp11", -41), (75, "rsrp12", -47), (78, "rsrp11", -41), (78, "rsrp12", -51),
                     (100, "snr22", 16), (100, "i02", 23), (101, "snr22", 14), (101, "i02", 24.5), (102, "snr22", 12.5), (102, "i02", 26), (103, "snr22", 11.6), (103, "i02", 27), (104, "snr22", 10.7), (104, "i02", 28), (105, "snr22", 9.8), (105, "i02", 29), (106, "snr22", 8.9), (106, "i02", 30.5), (107, "snr22", 8), (107, "i02", 31.5), (108, "snr22", 7), (108, "i02", 32.5),
                     (106, "n9", 10), (135, "snr22", 28), (135, "i02", 7), (140, "n9", 0)],
                    175, {**EARLY, **FAST, **RETURN, **NOISE, **RC3, **SHARE, **TARGET},
                    ["UE1 DU2 coverage", "UE1 PSA-B C2", "UE1 DU1 coverage", "UE2 DU1 late", "UE2 PSA-B C1", "UE1 PSA-A C4",
                     "UE2 DU2 coverage", "UE2 PSA-A C4"], None, "radio and core problems of both UEs in one run"),
    "share-border": ([(30, "rsrp12", -41), (30, "rsrp11", -42), (33, "rsrp12", -42), (33, "rsrp11", -41), (36, "rsrp12", -41), (36, "rsrp11", -42), (39, "rsrp12", -42), (39, "rsrp11", -41), (42, "rsrp12", -41), (42, "rsrp11", -42), (45, "rsrp12", -42), (45, "rsrp11", -41), (48, "rsrp12", -41), (48, "rsrp11", -42), (51, "rsrp12", -42), (51, "rsrp11", -41), (54, "rsrp12", -41), (54, "rsrp11", -42), (57, "rsrp12", -42), (57, "rsrp11", -41), (60, "rsrp12", -41), (60, "rsrp11", -42), (63, "rsrp12", -42), (63, "rsrp11", -41), (66, "rsrp12", -41), (66, "rsrp11", -42), (69, "rsrp12", -42), (69, "rsrp11", -41), (72, "rsrp12", -41), (72, "rsrp11", -42), (75, "rsrp12", -42), (75, "rsrp11", -41), (78, "rsrp12", -41), (78, "rsrp11", -42), (81, "rsrp12", -42), (81, "rsrp11", -41), (84, "rsrp12", -41), (84, "rsrp11", -42), (87, "rsrp12", -42), (87, "rsrp11", -41), ], 100, SHARE, ["UE1 DU2 coverage"], [], "UE1 stays at the border, +-1 dB: one handover, not back and forth"),
    "share-both-at-border": ([(30, "rsrp12", -41), (30, "rsrp21", -41)], 80, SHARE, ["UE2 DU1 coverage"], [],
                             "both at the border: UE2 moves, then they share DU1 and UE1 stays"),
    "share-ue2-leaves": ([(30, "rsrp21", -41), (30, "rsrp22", -44), (60, "rsrp22", -41), (60, "rsrp21", -45)], 90, SHARE,
                         ["UE2 DU1 coverage", "UE2 DU2 coverage"], ["UE2 DU1 coverage", "UE2 DU2 coverage"], "UE2 leaves UE1 at 3 dB, as before"),
    "share-ue1-leaves-late": ([(30, "rsrp11", -60), (50, "rsrp11", -41), (50, "rsrp12", -46), (70, "rsrp12", -50)], 90, SHARE,
                              ["UE1 DU2 coverage", "UE1 DU1 coverage"], ["UE1 DU2 coverage", "UE1 DU1 coverage"], "UE1 leaves UE2 at 8 dB, not at 5 dB"),
    "c3-link-lost": ([(30, "snr22", 6), (30, "link2", 0)], 60, RC3, [], None, "link of UE2 lost: no PSA change"),
    "c3-psa-dead": ([(30, "dead_a", 1)], 60, RC3, ["UE2 PSA-B C3", "UE1 PSA-B C2"], ["UE2 PSA-B C3", "UE1 PSA-B C2"],
                    "radio good, PSA-A broken: C3 as before"),
    "c3-psa-dead-radio-bad": ([(30, "snr22", 8), (30, "dead_a", 1)], 70, RC3, ["UE1 PSA-B C2", OUT, "UE2 PSA-B C3"], None,
                              "both at once: C3 of UE2 only after its handover"),
    # n9b: N9 delay of PSA-B; gone_b 1: PSA-B does not answer, also not the echo
    "target-both-slow": ([(30, "n9", 10), (30, "n9b", 10)], 90, TARGET, [], ["UE2 PSA-B C1"], "both PSAs slow: no PSA change"),
    "target-b-slower": ([(25, "n9b", 20), (40, "n9", 5)], 90, TARGET, [], ["UE2 PSA-B C1"], "PSA-B is the worse one: no PSA change"),
    "target-b-less-slow": ([(25, "n9b", 5), (40, "n9", 20)], 90, TARGET, ["UE2 PSA-B C1"], ["UE2 PSA-B C1"], "PSA-B slow, but better: PSA change"),
    "target-b-good-again": ([(30, "n9", 10), (30, "n9b", 10), (60, "n9b", 0)], 90, TARGET, ["UE2 PSA-B C1"], ["UE2 PSA-B C1"], "PSA change only when PSA-B is good again, at 60 s"),
    "target-b-gone": ([(25, "gone_b", 1), (40, "n9", 10)], 100, TARGET, [], None, "PSA-B dead, then PSA-A slow: no move back and forth"),
    # the two lab timelines of 14 Dec: Joint/exp/scenarios/psa-b-worse.txt and psa-b-dead.txt
    "lab-psa-b-worse": ([(25, "n9b", 20), (40, "n9", 10), (70, "n9b", 0), (100, "n9", 0)], 130, {**EARLY, **FAST, **RETURN, **NOISE, **RC3, **SHARE, **TARGET},
                        ["UE2 PSA-B C1", "UE2 PSA-A C4"], ["UE2 PSA-B C1", "UE2 PSA-A C4"], "PSA-B worse until 70 s: PSA change only after it, then back"),
    "lab-psa-b-dead": ([(25, "gone_b", 1), (40, "n9", 10), (85, "gone_b", 0), (115, "n9", 0)], 145, {**EARLY, **FAST, **RETURN, **NOISE, **RC3, **SHARE, **TARGET},
                       ["UE2 PSA-B C1", "UE2 PSA-A C4"], None, "PSA-B dead until 85 s: PSA change only after it, then back"),
    "target-b-gone-a-full": ([(25, "gone_b", 1), (40, "cap_a", 250)], 60, TARGET, [], None, "PSA-B dead, then PSA-A full: UE1 stays"),
    "target-b-gone-a-dead": ([(25, "gone_b", 1), (40, "dead_a", 1)], 60, TARGET, [], None, "both dead: no move"),
}


class Net:
    """Simulated network. step(t) writes everything that happens up to t into the files of the run folder."""
    def __init__(self, d, events, seed):
        self.rng, self.ev = random.Random(seed), sorted((T0 + s, k, v) for s, k, v in events)
        self.p = {"snr11": 28, "snr12": 28, "snr21": 28, "snr22": 28, "rsrp11": -41, "rsrp12": -51, "rsrp21": -46, "rsrp22": -41,
                  "n9": 0, "cap_a": 1e9, "cap_b": 1e9, "cam": 417, "dead_a": 0, "ho_fail": 0, "pipe": 1, "echo": 1, "late": 13,
                  "i01": 9, "i02": 7, "l1": 1, "link2": 1, "cochan": 0, "n9b": 0, "gone_b": 0}
        self.du, self.on, self.ho = {1: 1, 2: 2}, {1: 25, 2: 25}, {1: 0, 2: 0}
        self.gap = {1: 0.0, 2: 0.0}
        self.psa, self.next_psa, self.sid, self.subs = {"rob": "a", "cam": "a"}, [], 0, {}
        self.f = {n: open(os.path.join(d, n), "a") for n in ("robot-live.txt", "probe-live.txt", "counters.csv", "echo.csv",
                                                            "ran.csv", "ran_state.csv")}
        self.l1 = [os.path.join(d, "l1", f"du{n}", "nrL1_stats.log") for n in (1, 2)]
        for p in self.l1:
            os.makedirs(os.path.dirname(p))
        self.cmd = os.path.join(d, "cmd")
        open(self.cmd, "w").close()
        self.cmd_pos, self.c = 0, dict.fromkeys(CNT[1:], 0)
        self.f["counters.csv"].write(" ".join(CNT) + "\n")
        self.f["echo.csv"].write("t,exit,rtt_ms\n")
        self.f["ran.csv"].write(",".join(RAN_COLS) + "\n")
        self.f["ran_state.csv"].write(",".join(STATE_COLS) + "\n")
        self.t, self.k, self.moves = T0 - 1.0, 0, []

    def snr(self, u):
        """UL SNR of UE u. cochan 1 (joint-story, 13 Dec 20:40): the other UE disturbs it from the other DU if this DU is at least
        2 dB stronger for that UE, or less than 7 dB weaker in the 5 s after a handover of that UE."""
        d, o = self.du[u], 3 - u
        v = self.p[f"snr{u}{d}"]
        if self.p["cochan"] and self.du[o] != d:
            gap = self.p[f"rsrp{o}{d}"] - self.p[f"rsrp{o}{self.du[o]}"]
            if gap >= 2 or (gap > -7 and self.ho[o] and self.on[o] <= 5):
                v = min(v, 9)
        return v

    def full(self, x):
        n = self.p["cam"] if self.psa["cam"] == x else 0
        return n > self.p[f"cap_{x}"]

    def packet(self, t, name, seq, x):
        if not self.p["link2"] or t < self.gap[2] or self.p["dead_a" if x == "a" else "gone_b"]:
            return
        bad = self.snr(2) < self.p["late"]      # lab, 13 Dec: late already at 12 dB, the radio rule needs < 10 dB
        n9 = self.p["n9" if x == "a" else "n9b"]
        q = 60 if self.full(x) else 0
        ul = self.rng.uniform(2, 8) + n9 + q + (self.rng.uniform(4, 10) if bad else 0)
        dl = self.rng.uniform(2, 4) + n9
        self.f[name].write(f"seq={seq} rtt={ul + dl:.3f}ms rd={dl:.3f}ms sd={ul:.3f}ms ipdv=1µs\n")
        if name == "robot-live.txt":
            self.c[f"rob_ul_{x}"] += 1
            self.c[f"rob_dl_{x}"] += 1

    def second(self, t):
        """The tick of the xApp at a full second, and the 1 s samplers."""
        ran, st = "", ""
        for u in (1, 2):
            d, o = self.du[u], 3 - self.du[u]
            self.on[u] += 1
            r = dict(t_unix=t, du=d, rnti=f"{u}{d}ab", cu_ue_id=u, dl_mbps=0.3 if self.p["link2"] or u == 1 else 0, ul_mbps=(0.3 if self.p["link2"] else 0) if u == 2 else 4, ul_mcs=20.0,
                     pusch_snr=f"{self.snr(u) + self.rng.uniform(-.2, .2):.3f}", srv_rsrp_dbm=self.p[f"rsrp{u}{d}"],
                     nb_pci=o - 1, nb_rsrp_dbm=self.p[f"rsrp{u}{o}"], nb_age_ms=200, n_meas_cu=2)
            ran += ",".join(str(r[c]) for c in RAN_COLS) + "\n"
            st += f"{t},{u},{d},{u}{d}ab,{self.ho[u]},{self.on[u]}\n"
        self.f["ran.csv"].write(ran)
        self.f["ran_state.csv"].write(st)
        with open(self.cmd) as f:
            f.seek(self.cmd_pos)
            for ln in f.read().splitlines():
                u, d = map(int, re.match(r"ho (\d) (\d)$", ln).groups())
                self.moves.append((t - T0, f"UE{u} DU{d}"))
                if not self.p["ho_fail"]:
                    self.du[u], self.on[u], self.ho[u], self.gap[u] = d, 0, self.ho[u] + 1, t + 0.2
            self.cmd_pos = f.tell()
        for n, p in enumerate(self.l1, 1):
            if self.p["l1"]:
                with open(p, "w") as f:
                    f.write(f"max_IO = 42 (12), min_I0 = 0 (53), avg_I0 = 40 dB\nPRACH I0 = {self.p[f'i0{n}'] + self.rng.uniform(-.5, .5):.1f} dB\n")
                os.utime(p, (t, t))
        for x in "ab":
            if self.p["echo"]:
                ms = "" if x == "b" and self.p["gone_b"] else f"{0.08 + self.p['n9' if x == 'a' else 'n9b']:.3f}"
                self.f["echo.csv"].write(f"{t:.6f},{x},{ms}\n")

    def step(self, t_to):
        while self.t + 0.01 <= t_to + 1e-9:
            t0, self.t = self.t, self.t + 0.01
            while self.ev and self.ev[0][0] <= self.t:
                _, k, v = self.ev.pop(0)
                self.p[k] = v
                if k == "pipe":
                    os.rename(self.cmd, self.cmd + ".gone")   # the controller does not find it any more
                    self.cmd += ".gone"
            while self.next_psa and self.next_psa[0][0] <= self.t:
                _, f, x = self.next_psa.pop(0)
                self.psa[f] = x
            if self.t >= T0:
                self.k += 1
                self.packet(self.t, "robot-live.txt", self.k, self.psa["rob"])
                if self.k % 2 == 0:
                    self.packet(self.t, "probe-live.txt", self.k // 2, "a")
                x = self.psa["cam"]
                n = self.p["cam"] / 100 if self.t >= self.gap[1] else 0
                self.c[f"cam_psa_{x}"] += n
                dead = self.p["dead_a" if x == "a" else "gone_b"]
                self.c[f"cam_ul_{x}"] += 0 if dead else min(n, self.p[f"cap_{x}"] / 100)
            if int(self.t) != int(t0):
                self.second(int(self.t))
            if int(self.t - 0.2) != int(t0 - 0.2):
                self.f["counters.csv"].write(f"{self.t:.3f} " + " ".join(str(int(self.c[c])) for c in CNT[1:]) + "\n")
        for f in self.f.values():
            f.flush()

    def nef(self, req, now):
        if req.get_method() == "POST":
            f = "cam" if b"core-ctrl-cam" in req.data else "rob"
            self.sid += 1
            self.subs[str(self.sid)] = f
            x, code, loc = "b", 201, f"{req.full_url}/{self.sid}"
        else:
            f, x, code, loc = self.subs.pop(req.full_url.rsplit("/", 1)[-1]), "a", 204, ""
        self.moves.append((now - T0, f"UE{2 if f == 'rob' else 1} PSA-{x.upper()}"))
        self.next_psa.append((now + 0.3, f, x))
        return _Resp(code, loc)


class _Resp:
    def __init__(self, status, loc):
        self.status, self.headers = status, {"Location": loc}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def play(events, end, seed=1, env=None):
    """Runs the controller on one case. Returns (moves [(s, text with the rule)], rows of decisions.csv, rows of ran_decide.csv)."""
    real = time.time, time.sleep, urllib.request.urlopen, sys.stdout, dict(os.environ)
    with tempfile.TemporaryDirectory() as d:
        net, now = Net(d, events, seed), [T0 + 0.1]

        def sleep(s):
            now[0] += max(0.0, s)
            net.step(now[0])
        for k in [k for k in os.environ if k.startswith("E2E_")]:
            del os.environ[k]
        os.environ.update({"E2E_RUN_DIR": d, "E2E_CTRL_DURATION_S": str(end), "E2E_T0": repr(T0),
                           "E2E_CMD": net.cmd, "E2E_L1_DIR": os.path.join(d, "l1"), "E2E_ROB_GPSI": "x2", "E2E_ROB_DESC": "r", "E2E_CAM_GPSI": "x1",
                           "E2E_CAM_DESC": "c", **(env or {})})
        time.time, time.sleep = lambda: now[0], sleep
        urllib.request.urlopen = lambda req, timeout=None: net.nef(req, now[0])
        sys.stdout = io.StringIO()
        try:
            net.step(now[0])
            rc = joint_ctrl.main()
        finally:
            time.time, time.sleep, urllib.request.urlopen, sys.stdout = real[:4]
            os.environ.clear()
            os.environ.update(real[4])
        assert rc == 0
        rows = [list(csv.DictReader(ln for ln in open(os.path.join(d, n)) if ln[0] != "#"))
                for n in ("decisions.csv", "ran_decide.csv")]
    moves = []
    for r in rows[0]:
        if r["action"] != "STAY" and r["result"] == "ok":
            moves.append((float(r["t"]) - T0, f"UE{2 if r['flow'] == 'rob' else 1} PSA-{r['target'].upper()} {r['rule']}"))
    for r in rows[1]:
        if r["sent"] == "1":
            moves.append((float(r["t_ctrl"]) - T0, f"UE{r['cu_ue_id']} DU{r['target_du']} {r['cause']}"))
    return sorted(moves), rows[0], rows[1]


def overlap(moves, core, ran):
    """Text of two moves that run at the same time, else "". A handover runs while ho_state is pending; a PSA change runs until
    its row with "confirmed after"."""
    for r in ran:
        if r["ho_state"] == "pending" or r["sent"] == "1":
            t = float(r["t_ctrl"])
            if any(abs(float(c["t"]) - t) < 0.01 and (c["action"] != "STAY" or c["reason"].startswith("wait for")) for c in core):
                return f"handover and PSA change together at {t - T0:.1f} s"
    return ""


def broken():
    """Cases that must fail without the echo rule, and without the order of the moves (joint_rules/order.py)."""
    n_bad = 0
    real = handover.order.run
    for what, env, fn, cases in (
            ("echo rule off", {"E2E_ECHO_RULE": "off"}, real, ("2-uplink-breaks", "5-radio-then-core", "x-radio-bad-no-better-cell")),
            ("order of the moves off", {}, lambda core, ran, *_: (core, ran),
             ("7-both-at-once", "8-load-in-handover", "9-ue1-walks-psa-full"))):
        handover.order.run = fn
        for n in cases:
            events, end, want, _ = CASES[n]
            res = [play(events, end, s, env) for s in range(1, 6)]
            seen = sum([m for _, m in mv] != want if isinstance(want, list) else {m for _, m in mv} != want or bool(overlap(mv, c, r))
                       for mv, c, r in res)
            seen = max(seen, sum(bool(overlap(*x)) for x in res))
            n_bad += seen == 0
            print(f"{'ok  ' if seen else 'FAIL'} {what}, {n}: the error is seen in {seen}/5; last: "
                  + ", ".join(f"{t:.1f} s {m}" for t, m in res[-1][0]))
    handover.order.run = real
    return int(n_bad > 0)


def new_rules():
    bad, all_on = 0, {**EARLY, **FAST, **RETURN, **NOISE, **RC3, **SHARE, **TARGET}
    for n, (events, end, env, on, off, text) in NEW.items():
        res = [(play(events, end, s, env), play(events, end, s)) for s in range(1, 6)]
        ok = [[m for _, m in a[0]] == on and ([m for _, m in b[0]] == off or (off is None and [m for _, m in b[0]] != on)) and not overlap(*a) for a, b in res]
        if env is FAST:
            ok = [x and a[0][0][0] <= b[0][0][0] - 0.99 for x, (a, b) in zip(ok, res)]
        good = {"target-b-good-again": 60, "lab-psa-b-worse": 70}.get(n)      # s, PSA-B good again: same moves, but not before this time
        if good:
            ok = [x and a[0][0][0] > good > b[0][0][0] for x, (a, b) in zip(ok, res)]
        bad += not all(ok)
        show = [", ".join(f"{t:.1f} s {m}" for t, m in x[0]) or "no move" for x in res[-1]]
        print(f"{'ok  ' if all(ok) else 'FAIL'} {n}: {sum(ok)}/5 ({text}); on: {show[0]}; off: {show[1]}")
    for n, (events, end, want, _) in CASES.items():
        res = [play(events, end, s, all_on) for s in range(1, 6)]
        # the early rule may make the handover of the degradation rule: same move, other cause
        norm = [[m.replace("late", "degradation") for _, m in r[0]] for r in res]
        ok = [(set(g) == want and len(g) == len(want)) if isinstance(want, set) else g == want for g in norm]
        if n == "x-handover-fails":
            ok = [g[0] == want[0] and "UE2 PSA-B C1" in g and g.count(want[0]) <= 3 for g in norm]
        ok = [x and not overlap(*r) for x, r in zip(ok, res)]
        bad += not all(ok)
        print(f"{'ok  ' if all(ok) else 'FAIL'} all seven on, {n}: {sum(ok)}/5; last: "
              + (", ".join(f"{t:.1f} s {m}" for t, m in res[-1][0]) or "no move"))
    return int(bad > 0)


def main():
    args = sys.argv[1:]
    if "--new-rules" in args:
        return new_rules()
    if "--check-the-check" in args:
        return broken()
    verbose = "-v" in args
    names = [a for a in args if a != "-v"] or list(CASES)
    bad = 0
    for n in names:
        events, end, want, text = CASES[n]
        res = []
        for seed in range(1, 6):
            moves, core, ran = play(events, end, seed)
            got = [m for _, m in moves]
            ok = (set(got) == want and len(got) == len(want)) if isinstance(want, set) else got == want
            if n == "x-handover-fails":      # the same failed handover may be tried again after the block
                ok = got[0] == want[0] and "UE2 PSA-B C1" in got and got.count(want[0]) <= 3
            o = overlap(moves, core, ran)
            res.append(ok and not o)
            if verbose or not ok or o:
                print(f"   seed {seed}: " + ", ".join(f"{t:.1f} s {m}" for t, m in moves) + (f"  OVERLAP: {o}" if o else ""))
        bad += not all(res)
        first = ", ".join(f"{t:.1f} s {m}" for t, m in moves)
        print(f"{'ok  ' if all(res) else 'FAIL'} {n}: {sum(res)}/5 as expected ({text}); last: {first or 'no move'}")
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
