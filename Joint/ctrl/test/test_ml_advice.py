#!/usr/bin/env python3
"""Unit tests of the ML advice (mode joint-ml, E2E_ML_ADVICE=on): the reader (joint_rules/ml_advice.py), the late handover
(joint_rules/late.py), C1 (joint_rules/core_rules.py) and the radio check of C1 (handover.py fast_guard). No lab.
Usage: python3 -I -B Joint/ctrl/test/test_ml_advice.py"""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

_here = os.path.dirname(os.path.abspath(__file__))
_core = os.path.join(_here, "..", "..", "..", "Core", "ctrl")
for _p in (os.path.join(_core, "test"), _core, os.path.join(_here, ".."), _here):
    sys.path.insert(0, _p)
import decide                                                                # noqa: E402
import handover                                                              # noqa: E402
from joint_rules import core_rules, late, ml_advice                          # noqa: E402
from joint_rules.radio import RadioMem                                       # noqa: E402
from test_core_rules import JCFG, run                                        # noqa: E402
from test_decide import T, rob_metrics, snap                                 # noqa: E402

HEAD = "sec,ue,alarm,cause,p_a,t_done\n"
LCFG = dict(JCFG, early_ho="on", early_share_pct=80, early_win_s=5, early_snr_db=13, early_windows=2, cov_max_age_s=2,
            deg_max_gap_db=6, deg_block_s=300, ml_advice="on")


_TMP = tempfile.TemporaryDirectory()


class Rows:
    """A temporary advice file. add(): rows (sec, ue, alarm, cause, t_done)."""
    def __init__(self):
        fd, self.path = tempfile.mkstemp(suffix=".csv", dir=_TMP.name)
        os.close(fd)
        with open(self.path, "w") as f:
            f.write(HEAD)
        ml_advice.current = ml_advice.Advice(self.path)

    def add(self, *rows, end="\n"):
        with open(self.path, "a") as f:
            f.write("".join(f"{s},{u},{a},{c},0.5,{td}{end}" for s, u, a, c, td in rows))
        ml_advice.current.read()


def advise(t, cause="radio", alarm=1, ue=2, late_s=-0.1):
    """Row of the second of t, written late_s after t (negative: before the decision)."""
    return (int(t // 1), ue, alarm, cause, round(t + late_s, 3))


class Reader(unittest.TestCase):
    def tearDown(self):
        ml_advice.current = ml_advice._Off()

    def test_warning_of_its_own_second(self):
        r = Rows()
        r.add(advise(T + 0.3))
        self.assertEqual(ml_advice.current.warn(2, T + 0.3, ml_advice.RADIO), "radio")
        self.assertEqual(ml_advice.current.warn(2, T + 1.3, ml_advice.RADIO), "")        # next second: no row
        self.assertEqual(ml_advice.current.warn(1, T + 0.3, ml_advice.RADIO), "")        # other UE

    def test_cause_alarm_and_late_row(self):
        r = Rows()
        r.add(advise(T + 0.3, cause="core"), advise(T + 1.3, alarm=0), advise(T + 2.3, late_s=0.05))
        self.assertEqual(ml_advice.current.warn(2, T + 0.3, ml_advice.RADIO), "")
        self.assertEqual(ml_advice.current.warn(2, T + 0.3, ml_advice.CORE), "core")
        self.assertEqual(ml_advice.current.warn(2, T + 1.3, ml_advice.CORE + ml_advice.RADIO), "")
        self.assertEqual(ml_advice.current.warn(2, T + 2.3, ml_advice.RADIO), "")        # written after the decision

    def test_part_of_a_line_waits(self):
        r = Rows()
        with open(r.path, "a") as f:
            f.write(f"{int(T)},2,1,rad")
        ml_advice.current.read()
        self.assertEqual(ml_advice.current.warn(2, T + 0.3, ml_advice.RADIO), "")
        with open(r.path, "a") as f:
            f.write(f"io,0.5,{T + 0.2}\n")
        ml_advice.current.read()
        self.assertEqual(ml_advice.current.warn(2, T + 0.3, ml_advice.RADIO), "radio")

    def test_no_file_and_switch_off(self):
        a = ml_advice.start({"ml_advice": "on"}, "/nonexistent")
        a.read()
        self.assertEqual(a.warn(2, T, ml_advice.RADIO), "")
        self.assertIsInstance(ml_advice.start({"ml_advice": "off"}, "/x"), ml_advice._Off)


class Late(unittest.TestCase):
    """Late handover of UE2 with the advice."""
    def tearDown(self):
        ml_advice.current = ml_advice._Off()

    def play(self, share, n, warn=(), snr=11.0, echo=(0.1, 0.1)):
        mem, rmem = late.LateMem(), RadioMem()
        for k in range(n):
            t = T + k + 0.3
            if k in warn:
                self.rows.add(advise(t, cause=warn[k]))
            s = snap(t, rob_m=dict(rob_metrics(), ul_share_w=share))
            s.points["a"].metrics.update(echo=list(echo), echo_ref=0.07)
            ran = SimpleNamespace(serving="du1", metrics={"ul_snr": snr, "nb_du": "du2", "nb_rsrp": -45, "srv_rsrp": -42,
                                                          "nb_age_s": 0.5})
            d = late.run(s, ran, mem, rmem, LCFG)
        return d

    def setUp(self):
        self.rows = Rows()

    def test_without_advice_as_before(self):
        self.assertIsNone(self.play(95, 3))
        self.assertEqual(self.play(50, 1)["action"], "STAY")
        self.assertEqual(self.play(50, 2)["action"], "MOVE")

    def test_radio_warning_moves_in_one_window_with_a_good_share(self):
        d = self.play(95, 1, warn={0: "radio"})
        self.assertEqual((d["action"], d["target"]), ("MOVE", "du2"))
        self.assertIn("ML warning (radio)", d["reason"])
        self.assertEqual(self.play(95, 1, warn={0: "both"})["action"], "MOVE")

    def test_core_warning_does_not_count(self):
        self.assertIsNone(self.play(95, 2, warn={0: "core", 1: "core"}))
        self.assertEqual(self.play(50, 1, warn={0: "core"})["action"], "STAY")

    def test_other_conditions_stay(self):
        self.assertIsNone(self.play(95, 1, warn={0: "radio"}, snr=20))                 # good SNR
        self.assertIsNone(self.play(95, 1, warn={0: "radio"}, echo=(10.0, 10.0)))      # slow echo: the core is a cause
        self.assertIsNone(self.play(None, 1, warn={0: "radio"}))                       # no packets: no late handover

    def test_warning_only_in_its_window(self):
        d = self.play(95, 2, warn={0: "radio"})       # warning in window 1 only; window 2: share good, no warning
        self.assertIsNone(d)


class LateFast(unittest.TestCase):
    """E2E_LATE_SNR_FAST: condition 3 with the SNR of the last second (no advice)."""
    def setUp(self):
        ml_advice.current = ml_advice._Off()

    def play(self, med, last, drop, n=2, on="on", share=60):
        mem, rmem, cfg = late.LateMem(), RadioMem(), dict(LCFG, late_snr_fast=on, late_drop_db=6, late_drop_max_db=25)
        for k in range(n):
            s = snap(T + k + 0.3, rob_m=dict(rob_metrics(), ul_share_w=share))
            s.points["a"].metrics.update(echo=[0.1, 0.1], echo_ref=0.07)
            ran = SimpleNamespace(serving="du1", metrics={"ul_snr": med, "ul_snr_last": last, "ul_snr_drop3": drop, "nb_du": "du2",
                                                          "nb_rsrp": -45, "srv_rsrp": -42, "nb_age_s": 0.5})
            d = late.run(s, ran, mem, rmem, cfg)
        return d

    def test_median_still_high(self):
        self.assertIsNone(self.play(33, 20, 13, on="off"))           # as joint-new: the median of 5 s decides
        self.assertEqual(self.play(33, 20, 13)["action"], "MOVE")     # fall of 13 dB to 20 dB
        self.assertEqual(self.play(33, 12, 1)["action"], "MOVE")      # last second below 13 dB

    def test_no_fall_or_still_strong(self):
        self.assertIsNone(self.play(33, 20, 5))                      # fall smaller than 6 dB
        self.assertIsNone(self.play(33, 27, 6))                      # fell, but still at or above 25 dB
        self.assertIsNone(self.play(33, 20, None))                   # fewer than 4 seconds of SNR

    def test_other_conditions_stay(self):
        self.assertIsNone(self.play(33, 20, 13, share=95))           # UE2 on time: no move
        self.assertEqual(self.play(33, 20, 13, n=1)["action"], "STAY")   # 2 windows


class C1(unittest.TestCase):
    """C1 of UE2 with the advice (E2E_FAST_PSA: c1_windows 2)."""
    def tearDown(self):
        ml_advice.current = ml_advice._Off()

    def play(self, n, warn=(), echo=(10.1, 10.0), slow=True):
        self.rows = Rows()
        cfg, mem = dict(JCFG, c1_windows=2, ml_advice="on"), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        for k in range(n):
            t = T + k + 0.3
            if k in warn:
                self.rows.add(advise(t, cause=warn[k]))
            s = snap(t, rob_m=rob_metrics(slow=slow))
            s.points["a"].metrics.update(echo=list(echo), echo_ref=0.07)
            d = run(s, mem, cfg)[0]
        return d

    def test_without_advice_as_before(self):
        self.assertEqual(self.play(1)["action"], "STAY")
        self.assertEqual(self.play(2)["action"], "MOVE")

    def test_core_warning_moves_in_one_window(self):
        for c in ("core", "both"):
            d = self.play(1, warn={0: c})
            self.assertEqual((d["action"], d["target"], d["rule"]), ("MOVE", "b", "C1"))
            self.assertIn(f"ML warning ({c})", d["reason"])

    def test_radio_warning_does_not_count(self):
        self.assertEqual(self.play(1, warn={0: "radio"})["action"], "STAY")

    def test_condition_and_echo_still_needed(self):
        self.assertEqual(self.play(1, warn={0: "core"}, slow=False)["action"], "STAY")
        d = self.play(1, warn={0: "core"}, echo=(0.1, 0.1))
        self.assertEqual(d["action"], "STAY")
        self.assertIn("core path is fast", d["reason"])
        self.assertEqual(self.play(1, warn={0: "core"}, echo=())["action"], "STAY")        # no echo data: 3 windows

    def test_switch_off_reads_nothing(self):
        ml_advice.start({"ml_advice": "off"}, "/x")
        cfg, mem = dict(JCFG, c1_windows=2), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        s = snap(T + 0.3, rob_m=rob_metrics(slow=True))
        s.points["a"].metrics.update(echo=[10.1, 10.0], echo_ref=0.07)
        self.assertEqual(run(s, mem, cfg)[0]["action"], "STAY")


class FastGuard(unittest.TestCase):
    """handover.Radio.fast_guard: with a weak radio C1 needs c1_windows_no_echo windows, not with an ML warning of cause core."""
    def tearDown(self):
        ml_advice.current = ml_advice._Off()

    def guard(self, cause):
        r = Rows()
        if cause:
            r.add(advise(T + 0.3, cause=cause))
        me = SimpleNamespace(cfg=dict(LCFG, fast_psa="on"),
                             rows=[(None, SimpleNamespace(entities={"ue2": SimpleNamespace(metrics={"ul_snr_last": 8.0})}))])
        d = {"flow": "rob", "action": "MOVE", "rule": "C1", "reason": "x"}
        held = lambda d, why: dict(d, action="STAY", reason=why)       # noqa: E731
        return handover.Radio.fast_guard(me, [d], held, 1, T + 0.3)[0]["action"]

    def test_guard(self):
        self.assertEqual(self.guard(""), "STAY")
        self.assertEqual(self.guard("both"), "STAY")
        self.assertEqual(self.guard("core"), "MOVE")


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        _TMP.cleanup()
