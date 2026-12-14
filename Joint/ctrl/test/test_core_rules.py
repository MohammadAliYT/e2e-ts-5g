#!/usr/bin/env python3
"""Unit tests of the core rules with the echo (joint_rules/core_rules.py). The synthetic snapshots are those of the core
controller (Core/ctrl/test/test_decide.py). No lab, no files.
Usage: python3 -I -B Joint/ctrl/test/test_core_rules.py"""
import os
import sys
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
_core = os.path.join(_here, "..", "..", "..", "Core", "ctrl")
for _p in (os.path.join(_core, "test"), _core, os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import decide                                                                # noqa: E402
from joint_rules import core_rules                                           # noqa: E402
from test_decide import CFG, T, cam_metrics, rob_metrics, snap, stab         # noqa: E402

CORE_RULES = dict(decide.RULES)
JCFG = dict(CFG, echo_rule="on", echo_ms=2, echo_n=2, fast_psa="off", echo_return="off", c1_windows_no_echo=3, radio_c3="off", target_check="off")


def run(s, mem, cfg):
    core_rules.install(mem, cfg)
    return decide.run(s, mem, cfg)


class EchoRule(unittest.TestCase):
    """Echo rule of C1 (phase 6): UE2 late on PSA-A moves only if the echo of PSA-A is high too."""
    def play(self, echo, on="on", ref=0.07, n=3, rob_m=None):
        cfg, mem = dict(JCFG, echo_rule=on), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        for k in range(n):
            s = snap(T + k, rob_m=rob_m or rob_metrics(slow=True))
            s.points["a"].metrics.update(echo=echo, echo_ref=ref)
            d = run(s, mem, cfg)[0]
        return d

    def test_echo_low_stays(self):
        d = self.play([0.10, 0.09])
        self.assertEqual((d["action"], d["rule"]), ("STAY", "C1"))
        self.assertIn("core path is fast", d["reason"])

    def test_echo_high_moves_after_three_windows(self):
        self.assertEqual(self.play([10.1, 10.0], n=2)["action"], "STAY")
        d = self.play([10.1, 10.0])
        self.assertEqual((d["action"], d["target"], d["rule"]), ("MOVE", "b", "C1"))

    def test_one_high_echo_is_not_sufficient(self):
        self.assertEqual(self.play([0.1, 10.0])["action"], "STAY")

    def test_lost_echo_counts_as_high(self):
        self.assertEqual(self.play([None, None])["action"], "MOVE")

    def test_without_echo_data_as_before(self):
        self.assertEqual(self.play([], ref=0.07)["action"], "MOVE")
        self.assertEqual(self.play([0.1, 0.1], ref=None)["action"], "MOVE")

    def test_rule_off_as_before(self):
        self.assertEqual(self.play([0.1, 0.1], on="off")["action"], "MOVE")

    def test_fault_does_not_wait_for_the_echo(self):
        m = dict(rob_metrics(), n=0)
        d = self.play([0.1, 0.1], n=2, rob_m=m)
        self.assertEqual((d["action"], d["rule"]), ("MOVE", "C3"))

    def test_fast_rule_needs_three_windows_without_echo(self):
        for n, want in ((2, "STAY"), (3, "MOVE")):
            mem = {"rob": decide.RuleMem(), "cam": decide.CamMem()}
            for k in range(n):
                d = run(snap(T + k, rob_m=rob_metrics(slow=True)), mem,
                               dict(JCFG, c1_windows=2))[0]
            self.assertEqual(d["action"], want)


class EchoReturn(unittest.TestCase):
    """C4 with the echo (E2E_ECHO_RETURN): probe on PSA-A against the packets of UE2 on PSA-B."""
    def play(self, echo, prb, rob, on="on", n=11):
        cfg, mem = dict(JCFG, echo_return=on), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        for k in range(n):
            s = snap(T + k, rob_serving="b", rob_m=dict(rob_metrics(), ul_min_w=rob[0], dl_min_w=rob[1]),
                     rob_stab=stab(cause="C1", last_move_t=T - 60))
            s.points["a"].metrics.update(echo=echo, echo_ref=0.07, win_ul_min=prb[0], win_dl_min=prb[1])
            d = run(s, mem, cfg)[0]
        return d["action"]

    def test_weak_radio_returns(self):        # both 3 ms slower than the reference: only the radio
        self.assertEqual(self.play([0.1, 0.1], (5.5, 4.9), (5.0, 4.5)), "RETURN")
        self.assertEqual(self.play([0.1, 0.1], (5.5, 4.9), (5.0, 4.5), on="off"), "STAY")

    def test_needs_ten_seconds(self):
        self.assertEqual(self.play([0.1, 0.1], (2.0, 2.0), (2.0, 2.0), n=10), "STAY")

    def test_full_psa_a_stays(self):          # queue on N6: echo fast, probe slow
        self.assertEqual(self.play([0.1, 0.1], (60.0, 2.0), (2.0, 2.0)), "STAY")

    def test_slow_or_lost_echo_stays(self):
        for echo in ([10.1, 10.1], [0.1, 10.1], [0.1, None]):
            self.assertEqual(self.play(echo, (2.0, 2.0), (2.0, 2.0)), "STAY")

    def test_without_echo_data_reference_rule(self):
        self.assertEqual(self.play([], (2.0, 2.0), (2.0, 2.0)), "RETURN")
        self.assertEqual(self.play([], (5.5, 4.9), (5.0, 4.5)), "STAY")


class Ue2First(unittest.TestCase):
    """E2E_FAST_PSA: C2 needs one window and C3 two. On a broken PSA-A UE2 must go first."""
    def play(self, fast):
        cfg = dict(JCFG, fast_psa=fast, c2_windows=1)
        mem, out = {"rob": decide.RuleMem(), "cam": decide.CamMem()}, []
        for k in range(2):
            d = run(snap(T + k, rob_m=dict(rob_metrics(), n=0), cam_m=cam_metrics(share_a=0.0)), mem, cfg)
            out.append([x["flow"] + " " + x["rule"] for x in d if x["action"] != "STAY"])
        return out

    def test_ue1_waits_one_window(self):
        self.assertEqual(self.play("on"), [[], ["rob C3"]])
        self.assertEqual(self.play("off")[0], ["cam C2"])


class RadioC3(unittest.TestCase):
    """E2E_RADIO_C3: C3 waits while the radio of UE2 is bad, on both PSAs. The count goes on: it moves at once after that."""
    def play(self, serving, bad, on="on", n=2):
        cfg, mem = dict(JCFG, radio_c3=on), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        for k in range(n):
            core_rules.install(mem, cfg, lambda: bad(k))
            s = snap(T + k, rob_serving=serving, rob_m=dict(rob_metrics(), n=0), rob_stab=stab(cause="C1", last_move_t=T - 60)
                     if serving == "b" else None)
            d = decide.run(s, mem, cfg)[0]
        return d

    def test_waits_only_while_the_radio_is_bad(self):
        for x, want in (("a", "MOVE"), ("b", "RETURN")):
            d = self.play(x, lambda k: "last UL SNR of UE2 6.6 dB")
            self.assertEqual((d["action"], d["rule"]), ("STAY", "C3"))
            self.assertIn("6.6 dB", d["reason"])
            self.assertEqual(self.play(x, lambda k: "")["action"], want)
            self.assertEqual(self.play(x, lambda k: "bad", on="off")["action"], want)
            self.assertEqual(self.play(x, lambda k: "bad" if k < 4 else "", n=5)["action"], want)


class TargetCheck(unittest.TestCase):
    """E2E_TARGET_CHECK: no move to a PSA-B that is lost, and C1 only to a faster one."""
    def play(self, a, b, on="on", n=3, back=None, **kw):
        cfg, mem = dict(JCFG, target_check=on), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        for k in range(n):
            s = snap(T + k, **(kw or dict(rob_m=rob_metrics(slow=True))))
            s.points["a"].metrics.update(echo=a, echo_ref=0.07)
            s.points["b"].metrics.update(echo=b if back is None or k < n - 1 else back, echo_ref=0.07)
            d = run(s, mem, cfg)
        return d

    def test_c1(self):
        good, slow, lost = [0.08, 0.07], [10.1, 10.0], [None, None]
        for a, b, want in ((slow, good, "MOVE"), (slow, slow, "STAY"), ([5.1, 5.0], [20.1, 20.0], "STAY"), ([20.1, 20.0], [5.1, 5.0], "MOVE"),
                           (slow, lost, "STAY"), (slow, [0.08, None], "STAY"), (slow, [None, 0.08], "STAY"), (lost, good, "MOVE"),
                           (lost, lost, "STAY"), (lost, slow, "MOVE"), (slow, [], "MOVE"), (slow, [None], "MOVE"), ([], slow, "MOVE"),
                           ([], lost, "STAY")):
            d = self.play(a, b)[0]
            self.assertEqual((d["action"], d["rule"]), (want, "C1"), (a, b))
            self.assertEqual(self.play(a, b, on="off")[0]["action"], "MOVE")
        self.assertIn("PSA-B is not 2 ms faster (echo of PSA-B 10.10/10.00 ms, of PSA-A 10.10/10.00 ms)", self.play(slow, slow)[0]["reason"])

    def test_moves_at_once_when_psa_b_is_good_again(self):
        self.assertEqual(self.play([10.1, 10.0], [None, None], n=6, back=[0.08, 0.07])[0]["action"], "MOVE")

    def test_c3_only_if_lost(self):
        m = dict(rob_m=dict(rob_metrics(), n=0))
        self.assertEqual(self.play([0.1, 0.1], [None, None], n=2, **m)[0]["action"], "STAY")
        self.assertEqual(self.play([0.1, 0.1], [10.1, 10.0], n=2, **m)[0]["action"], "MOVE")

    def test_c2_only_if_lost_and_the_full_mark_stays(self):
        full = dict(cam_m=cam_metrics(share_a=50.0))
        d = self.play([0.1, 0.1], [None, None], **full)[1]
        self.assertEqual((d["action"], d["rule"], d["full"]), ("STAY", "C2", "a"))
        self.assertEqual(self.play([0.1, 0.1], [10.1, 10.0], **full)[1]["action"], "MOVE")

    def test_way_back_is_not_checked(self):
        d = self.play([None, None], [0.1, 0.1], n=2, rob_serving="b", rob_m=dict(rob_metrics(), n=0), rob_stab=stab(cause="C1", last_move_t=T - 60))[0]
        self.assertEqual((d["action"], d["target"]), ("RETURN", "a"))


class CoreNotChanged(unittest.TestCase):
    def test_own_rules_only_after_install(self):
        self.assertEqual(CORE_RULES, {"rob": decide.rules.robot, "cam": decide.rules.camera})


if __name__ == "__main__":
    unittest.main(verbosity=1)
