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
JCFG = dict(CFG, echo_rule="on", echo_ms=2, echo_n=2, fast_psa="off", echo_return="off", c1_windows_no_echo=3, radio_c3="off", target_check="off", ue1_c3="off")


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


class Ue1C3(unittest.TestCase):
    """E2E_UE1_C3: UE1 leaves a PSA with 0 packets of UE1 and a lost echo (case ml-r19: N9 of PSA-B cut, UE1 on PSA-B)."""
    LOST, GOOD = [None, None], [0.06, 0.05]
    R19 = stab(cause="C2", last_move_t=T - 60, last_full_t={"a": T - 60})   # as ml-r19: no trial return (PSA-A full 60 s ago)

    def play(self, got=0, ex=None, ey=None, on="on", n=2, serving="b", rob_serving="a", rob_n=100, cam_stab=None):
        cfg, mem = dict(JCFG, ue1_c3=on), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        core_rules.install(mem, cfg)
        y = "a" if serving == "b" else "b"
        out = []
        for k in range(n):
            cm = dict(cam_metrics(), **{f"pkts_{serving}": got, f"psa_{serving}": got})
            s = snap(T + k, rob_serving=rob_serving, cam_serving=serving, rob_m=dict(rob_metrics(), n=rob_n), cam_m=cm,
                     rob_stab=stab(cause="C1", last_move_t=T - 60) if rob_serving == "b" else None,
                     cam_stab=cam_stab or self.R19)
            s.points[serving].metrics.update(echo=self.LOST if ex is None else ex, echo_ref=0.05)
            s.points[y].metrics.update(echo=self.GOOD if ey is None else ey, echo_ref=0.05)
            out.append({d["flow"]: d for d in decide.run(s, mem, cfg)})
        return out

    def test_ml_r19_moves_after_two_windows(self):
        out = self.play()
        self.assertEqual(out[0]["cam"]["action"], "STAY")
        d = out[1]["cam"]
        self.assertEqual((d["action"], d["target"], d["rule"], d["block"]), ("RETURN", "a", "C3", "b"))
        self.assertIn("0 packets of UE1 on PSA-B and echo of PSA-B lost/lost in 2 windows", d["reason"])

    def test_one_lost_echo_counts(self):
        """While the echoes of a PSA are lost, it gets one echo each 1.6 s: one or two echoes in the last 3 s."""
        self.assertEqual(self.play(ex=[None])[1]["cam"]["action"], "RETURN")

    def test_also_from_psa_a(self):
        d = self.play(serving="a", rob_serving="b")[1]["cam"]
        self.assertEqual((d["action"], d["target"], d["block"]), ("MOVE", "b", "a"))

    def test_no_move(self):
        for kw in (dict(on="off"), dict(got=400), dict(got=None), dict(ex=[0.06, None]), dict(ex=[]), dict(ey=self.LOST), dict(ey=[None])):
            d = self.play(**kw)[1]["cam"]
            self.assertEqual(d["action"], "STAY", kw)
        self.assertIn("echo of PSA-A is lost too", self.play(ey=self.LOST)[1]["cam"]["reason"])

    def test_count_restarts(self):
        cfg, mem = dict(JCFG, ue1_c3="on"), {"rob": decide.RuleMem(), "cam": decide.CamMem()}
        core_rules.install(mem, cfg)
        acts = []
        for k, got in enumerate((0, 400, 0, 0)):
            cm = dict(cam_metrics(), pkts_b=got, psa_b=got)
            s = snap(T + k, cam_serving="b", cam_m=cm, cam_stab=self.R19)
            s.points["b"].metrics.update(echo=self.LOST, echo_ref=0.05)
            s.points["a"].metrics.update(echo=self.GOOD, echo_ref=0.05)
            acts.append(decide.run(s, mem, cfg)[1]["action"])
        self.assertEqual(acts, ["STAY", "STAY", "STAY", "RETURN"])

    def test_to_a_psa_with_a_full_mark(self):
        d = self.play(cam_stab=stab(cause="C2", last_move_t=T - 60, last_full_t={"a": T - 30}, blocked_until={"a": T + 30}))[1]["cam"]
        self.assertEqual(d["action"], "RETURN")
        self.assertIn("full mark", d["reason"])

    def test_ue2_first_on_the_same_psa(self):
        out = self.play(rob_serving="b", rob_n=0)
        self.assertEqual((out[1]["rob"]["action"], out[1]["rob"]["rule"]), ("RETURN", "C3"))
        self.assertEqual(out[1]["cam"]["action"], "STAY")
        self.assertIn("one move per window", out[1]["cam"]["reason"])


class CoreNotChanged(unittest.TestCase):
    def test_own_rules_only_after_install(self):
        self.assertEqual(CORE_RULES, {"rob": decide.rules.robot, "cam": decide.rules.camera})


if __name__ == "__main__":
    unittest.main(verbosity=1)
