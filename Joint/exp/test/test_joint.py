#!/usr/bin/env python3
"""Tests of the joint runner without the lab: python3 -B Joint/exp/test/test_joint.py
The tests with recorded pilots need results/joint-pilots/ (not in git); without it they are skipped."""
import csv
import glob
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(HERE, ".."))
import joint_eval  # noqa: E402
import queue_log   # noqa: E402
import timeline    # noqa: E402


class Timeline(unittest.TestCase):
    def test_same_time_and_order(self):
        init, end, steps = timeline.parse("30 loss ue1 du2 6\n20 n9 10 # slow\n20 n9 b 5\n20 noise du2 -50\n60 end\ninit loss ue2 du1 5\n")
        self.assertEqual((init, end), (["loss ue2 du1 5"], 60))
        self.assertEqual(steps, [(20, ["n9 10", "n9 b 5"], ["noise du2 -50"]), (30, [], ["loss ue1 du2 6"])])

    def test_errors(self):
        for bad in ("20 n9 10\n", "10 n9 10\n60 end\n", "20 jump\n60 end\n", "20 n9 c 10\n60 end\n", "20 n9 b\n60 end\n", "20 n9 cut\n60 end\n", "20 loss ue3 du1 5\n60 end\n",
                    "70 n9 0\n60 end\n", "20 fault a on\n30 rate a 3\n60 end\n", "60.5 end\n", "60 end\n70 end\n",
                    "20 noise du1 50\n60 end\n"):
            with self.assertRaises(timeline.TimelineError, msg=bad):
                timeline.parse(bad)

    def test_fault_b_needs_no_start_limit(self):
        with self.assertRaises(timeline.TimelineError):
            timeline.parse("20 fault b on\n60 end\n", "6")
        self.assertEqual(len(timeline.parse("20 fault b on\n60 end\n", "off")[2]), 1)

    def test_scenarios(self):
        for f in glob.glob(os.path.join(HERE, "..", "scenarios", "*.txt")):
            with open(f) as h:
                timeline.parse(h.read(), "6")


class Queue(unittest.TestCase):
    """Texts from tc -s -j (iproute2 of this host, 13 Dec)."""

    def test_tbf(self):
        t = ('[{"kind":"tbf","handle":"60:","root":true,"options":{},"bytes":90,"packets":7,"drops":3,"overlimits":0,'
             '"requeues":0,"backlog":2400,"qlen":2}]')
        self.assertEqual(queue_log.root_row(t), ("tbf", 7, 3, 2400, 2))

    def test_no_limit_is_empty_not_zero(self):
        t = '[{"kind":"noqueue","handle":"0:","root":true,"packets":0,"drops":0,"backlog":0,"qlen":0}]'
        self.assertEqual(queue_log.root_row(t), ("none", "", "", "", ""))
        self.assertIsNone(queue_log.root_row(""))


def pilot_as_run(pattern, mode, steps, extra=(), cam=4.0):
    """Copy of a pilot run in the form of a joint run; the logs that the pilots did not have are made here."""
    src = sorted(glob.glob(os.path.join(ROOT, "results", "joint-pilots", pattern)))
    if not src:
        raise unittest.SkipTest(f"no recorded run {pattern}")
    src = src[0]
    d = tempfile.mkdtemp()
    for f in os.listdir(src):
        if not f.endswith((".pcap", "settings.txt")):
            shutil.copy(os.path.join(src, f), d)
    old = dict(x.split("=", 1) for x in open(os.path.join(src, "settings.txt")).read().split("\n") if x.startswith("t0="))
    t0 = float(old["t0"])
    end = 140 if "p1" in pattern else 90
    with open(os.path.join(d, "settings.txt"), "w") as f:
        f.write(f"scenario=x\nmode={mode}\nrun=1\nCAM_RATE_MBIT={cam}\nRATE_B_MBIT=6\nHUB_INIT=loss ue1 du2 10;loss ue2 du1 5\n"
                f"t0={t0}\nend_ue1=du1\nend_ue2=du1\nxapp_alive=yes\nsession_kept=yes\ntend={t0 + end}\n" + "".join(extra))
    with open(os.path.join(d, "events.csv"), "w") as f:
        f.write("t_plan,t_real,side,type,target,value,result\n")
        for t, rest in steps:
            f.write(f"{t},{t0 + t},{rest},ok\n")
    rows = open(os.path.join(d, "counters.csv")).read().splitlines()
    with open(os.path.join(d, "counters.csv"), "w") as f:
        f.write(rows[0] + " rob_psa_a rob_psa_b\n" + "".join(r + " 0 0\n" for r in rows[1:]))
    with open(os.path.join(d, "echo.csv"), "w") as e, open(os.path.join(d, "queue.csv"), "w") as q:
        e.write("t,exit,rtt_ms\n")
        q.write(queue_log.HEADER + "\n")
        for s in range(end):
            for x in "ab":
                e.write(f"{t0 + s + .5},{x},0.1\n")
                for k in ("ul", "dl"):
                    q.write(f"{t0 + s + .5},{x},{k},tbf,1,0,0,0\n")
    return d


class RecordedP1(unittest.TestCase):
    """P1 (12 Dec, both controllers): known moves at 44.4 s, 83.1 s and 131.1 s."""

    def setUp(self):
        self.dir = pilot_as_run("p1-realtime-20261212*", "both", [
            (20, "ran,noise,du2,-56"), (25, "ran,noise,du2,-55"), (80, "core,n9,a,10"), (95, "core,cam-load,ue1,4"),
            (120, "core,n9,a,0"), (120, "core,cam-load,ue1,off")])
        self.run_ = joint_eval.Run(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_moves(self):
        m = joint_eval.all_moves(self.run_)
        self.assertEqual([(x["ue"], x["target"], x["rule"], x["result"]) for x in m],
                         [("UE2", "DU1", "degradation", "confirmed"), ("UE2", "PSA-B", "C1", "confirmed"),
                          ("UE2", "PSA-A", "C4", "confirmed")])
        for x, want in zip(m, (44.4, 83.1, 131.1)):
            self.assertAlmostEqual(x["s"], want, delta=1.1)

    def test_checks_pass(self):
        self.assertEqual([c for c in joint_eval.checks(self.run_) if not c[1]], [])

    def test_moves_not_allowed_in_mode_none(self):
        self.run_.mode = "none"
        self.assertEqual([c[0] for c in joint_eval.checks(self.run_) if not c[1]], ["J2", "J3"])

    def test_missing_log(self):
        with open(os.path.join(self.dir, "echo.csv"), "w") as f:
            f.write("t,exit,rtt_ms\n")
        self.assertEqual([c[0] for c in joint_eval.checks(self.run_) if not c[1]], ["J4"])

    def test_failed_event(self):
        self.run_.events[0]["result"] = "FAILED"
        self.assertEqual([c[0] for c in joint_eval.checks(self.run_) if not c[1]], ["J5"])

    def test_kpis(self):
        k = joint_eval.kpis(self.run_)
        trips = json.load(open(os.path.join(self.dir, "robot-irtt.json")))["round_trips"]
        ul = 100 * sum(r.get("delay", {}).get("send", 1e12) <= 10e6 for r in trips) / len(trips)
        self.assertAlmostEqual(k["ue2_ul_in10"], ul, delta=0.3)
        self.assertAlmostEqual(k["ue1_mbps"], 4 + 4 * 25 / 140, delta=0.15)   # 4 Mbit/s, and 4 more for 25 s
        self.assertLess(k["ue1_loss_pct"], 1.5)

    def test_labels(self):
        rows = [r for r in joint_eval.labels(self.run_) if r[1] == "n9"]
        self.assertEqual([(r[3], r[4], r[7], r[8]) for r in rows],
                         [("0", "yes", "0.0", "80.0"), ("10", "no", "80.0", "120.0"), ("0", "yes", "120.0", "140.0")])

    def test_labels_psa_b(self):
        self.run_.events[2]["target"] = "b"         # 80 s
        rows = [r for r in joint_eval.labels(self.run_) if r[1:3] == ["n9", "b"]]
        self.assertEqual([(r[3], r[4], r[7], r[8]) for r in rows], [("0", "yes", "0.0", "80.0"), ("10", "no", "80.0", "140.0")])

    def test_summary(self):
        s = os.path.join(self.dir, "summary.csv")
        joint_eval.results(self.run_, s, "yes", "")
        joint_eval.results(self.run_, s, "no", "V6 FAIL a; b")
        rows = list(csv.DictReader(open(s)))
        self.assertEqual([(r["valid"], r["ue2_handovers"], r["ue2_exit_moves"]) for r in rows], [("yes", "1", "2"), ("no", "1", "2")])


class RecordedP4(unittest.TestCase):
    """P4 (13 Dec): nobody decides, UE2 loses its link at 76 s. This is a result, the run stays valid."""

    def test_lost_link(self):
        d = pilot_as_run("p4-cu-margin-20261213-150923", "none", [(20, "ran,loss,ue1-du1,3")], ["end_ue2=none\n"], cam=1.0)
        try:
            for f in ("ctrl-ti.log", "decisions.csv"):
                open(os.path.join(d, f), "w").close()
            run = joint_eval.Run(d)
            self.assertEqual([c for c in joint_eval.checks(run) if not c[1]], [])
            self.assertEqual([round(t - run.t0) for t in run.lost(2)], [76])
            k = joint_eval.kpis(run)
            self.assertGreater(k["ue2_outage_ms"], 12000)
            self.assertLess(k["both_ok_pct"], 88)
        finally:
            shutil.rmtree(d)


def joint_run(name):
    """A recorded run of the joint runner (only read)."""
    d = os.path.join(ROOT, "results", "joint", name)
    if not os.path.isdir(d):
        raise unittest.SkipTest(f"no recorded run {name}")
    return joint_eval.Run(d)


class RecordedJoint(unittest.TestCase):
    def test_lost_link_without_reestablishment(self):
        """The DU removed UE1 (UL dead at 52 s), the UE log has no re-establishment: a result, not a missing log."""
        run = joint_run("radio-then-core-core-20261214-012508")
        self.assertEqual([c for c in joint_eval.checks(run) if not c[1]], [])
        self.assertEqual([round(t - run.t0) for t in run.lost(1)], [52])
        self.assertEqual(run.lost(2), [])

    def test_no_lost_link_after_a_read_error(self):
        """end_ue2=none, but UE2 sent data until the last second: the runner read the file of the DU while it was empty."""
        run = joint_run("psa-b-worse-joint-new-20261214-145950")
        self.assertEqual((run.set["end_ue2"], run.lost(2)), ("none", []))

    def test_missing_radio_log_still_fails(self):
        """The same gap, but UE1 has a link at the end: the log is incomplete (J4), and so is its traffic result (J5)."""
        run = joint_run("radio-then-core-core-20261214-012508")
        run.set["end_ue1"] = "du1"
        self.assertEqual([c[0] for c in joint_eval.checks(run) if not c[1]], ["J4", "J5"])

    def test_cu_fault(self):
        for name in ("joint-story-joint-20261214-082704", "joint-story-ran-20261213-212847"):
            run = joint_run(name)
            self.assertEqual(joint_eval.cu_faults(run), [(2, 1)])
            self.assertEqual([c for c in joint_eval.checks(run) if not c[1]], [])   # a mark only
        self.assertEqual(joint_eval.cu_faults(joint_run("joint-story-joint-20261214-060043")), [])


class CuFault(unittest.TestCase):
    ACK, REL = "HO acknowledged: Send reconfiguration for UE 2/RNTI 7815...", "UE 2 Handover: trigger release on cell PCI 1"
    DROP = "unexpected DU UE ID 37142 received, expected it to be 30741"

    def faults(self, *lines):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "cu.out"), "w") as f:
                f.write("\n".join(lines))
            return joint_eval.cu_faults(joint_eval.Run(d))

    def test_cases(self):
        self.assertEqual(self.faults(self.ACK, self.REL, self.ACK, self.DROP), [(2, 2)])
        self.assertEqual(self.faults(self.ACK, self.DROP, self.REL), [])     # message dropped, handover completed
        self.assertEqual(self.faults(self.ACK), [])                          # not completed for another reason
        self.assertEqual(self.faults(self.DROP, self.ACK, self.REL), [])


class LostCommand(unittest.TestCase):
    ACK = "[NR_RRC] HO acknowledged: Send reconfiguration for UE 2/RNTI %s..."
    GOT = "1797247377.005652 [NR_RRC] [UE 0] RNTI 0x%s Processing reconfigurationWithSync"

    def run_with(self, d, cu, ue2):
        for name, lines in (("cu.out", cu), ("ue2.log", ue2)):
            with open(os.path.join(d, name), "w") as f:
                f.write("\n".join(lines))
        return joint_eval.Run(d)

    def test_cases(self):
        sent = [self.ACK % "45eb", self.ACK % "0a52"]      # the CU writes 4 digits, the UE no leading zero
        for ue2, want in (([self.GOT % "45eb", self.GOT % "a52"], []), ([self.GOT % "45eb"], [(2, 2)]),
                          ([self.GOT % "a52"], [(2, 1)]), ([], [])):      # no UE log: no mark
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(joint_eval.lost_commands(self.run_with(d, sent, ue2)), want)

    def test_summary(self):
        with tempfile.TemporaryDirectory() as d:
            run, s = self.run_with(d, [self.ACK % "b2a5"], ["no command"]), os.path.join(d, "summary.csv")
            joint_eval.results(run, s, "yes", "")
            with open(s) as f:
                row = next(csv.DictReader(f))
            self.assertEqual((row["valid"], row["why"]), ("yes", "J7 NOTE command lost: UE2 handover 1"))


class EmptyRun(unittest.TestCase):
    def test_invalid_start(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "settings.txt"), "w") as f:
                f.write("scenario=idle\nmode=both\nrun=1\n")
            s = os.path.join(d, "summary.csv")
            joint_eval.results(joint_eval.Run(d), s, "no", "INVALID lab start failed")
            self.assertEqual(list(csv.DictReader(open(s)))[0]["both_ok_pct"], "-")


if __name__ == "__main__":
    unittest.main(warnings="ignore")
