#!/usr/bin/env python3
"""Tests of the pilot tools without the lab: python3 -B Joint/pilots/test_pilots.py"""
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtpu_echo  # noqa: E402
import p1_eval    # noqa: E402
import p3_eval    # noqa: E402
import p5_late    # noqa: E402
import p6_start   # noqa: E402
import p7_harq    # noqa: E402

PORT = 32152


class Responder(threading.Thread):
    """Answers as gtp5g gtp1c_handle_echo_req: type 2, length 6, the same sequence number, recovery IE, to the
    source port of the request. Drops each request with a sequence number in <drop>."""

    def __init__(self, ip, delay, drop=()):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((ip, PORT))
        self.delay, self.drop = delay, drop

    def run(self):
        while True:
            data, addr = self.sock.recvfrom(2048)
            flags, kind, length, teid, seq = struct.unpack("!BBHIH", data[:10])
            assert (flags, kind, length, teid, len(data)) == (0x32, 1, 4, 0, 12)
            if seq not in self.drop:
                time.sleep(self.delay)
                self.sock.sendto(struct.pack("!BBHIHBBBB", 0x32, 2, 6, 0, seq, 0, 0, 14, 0), addr)


class Echo(unittest.TestCase):
    def test_delay_and_loss(self):
        Responder("127.0.0.12", 0.010, drop=(3,)).start()
        Responder("127.0.0.13", 0.0).start()
        rows = gtpu_echo.measure("127.0.0.11", {"a": "127.0.0.12", "b": "127.0.0.13"}, 1, 0.05, 0.3, port=PORT)
        a = [r[3] for r in rows if r[1] == "a"]
        b = [r[3] for r in rows if r[1] == "b"]
        self.assertEqual((len(a), len(b)), (20, 20))
        self.assertEqual([i for i, v in enumerate(a) if v is None], [3])
        self.assertTrue(all(10 <= v < 15 for v in a if v is not None), a)
        self.assertTrue(all(v < 5 for v in b), b)

    def test_other_packets(self):
        self.assertIsNone(gtpu_echo.response_seq(b"\x32\x02"))
        self.assertIsNone(gtpu_echo.response_seq(gtpu_echo.request(7)))   # a request is not a response


class P3(unittest.TestCase):
    def result(self, n9_a, n9_b=0.1, lost=0.0, psa="a"):
        med = {(p, x): 0.1 for p in p3_eval.PHASES for x in "ab"}
        med["n9", "a"], med["n9", "b"] = n9_a, n9_b
        miss = {k: 0.0 for k in med}
        miss["load", "a"] = lost
        return [name for name, ok, _ in p3_eval.check(med, miss, 10, psa) if not ok]

    def test_check(self):
        self.assertEqual(self.result(10.1), [])
        self.assertEqual(self.result(20.1), ["P3b"])          # both directions delayed
        self.assertEqual(self.result(0.1), ["P3b"])           # no effect
        self.assertEqual(self.result(10.1, n9_b=10.1), ["P3c"])
        self.assertEqual(self.result(10.1, lost=5.0), ["P3a"])

    def test_check_psa_b(self):
        self.assertEqual(self.result(0.1, n9_b=10.1, psa="b"), [])
        self.assertEqual(self.result(10.1, n9_b=0.1, psa="b"), ["P3b", "P3c"])     # the delay is on the wrong PSA


class P1(unittest.TestCase):
    def test_moves(self):
        ran = [{"t_unix": "130", "cu_ue_id": "2", "target_du": "1", "cause": "degradation", "sent": "1"},
               {"t_unix": "131", "cu_ue_id": "2", "target_du": "", "cause": "none", "sent": "0"}]
        core = [{"t": "128.5", "flow": "rob", "rule": "C1", "target": "b"}, {"t": "129.5", "flow": "cam", "rule": "", "target": ""}]
        self.assertEqual([t for t, _ in p1_eval.moves(ran, core, 100)], [28.5, 30.0])


class LateReport(unittest.TestCase):
    """P5: the lines are those of oai-cu-srb1-sn-log.patch and of the CU (cu.out of the joint runs)."""
    HO = "[NR_RRC] HO acknowledged: Send reconfiguration for UE 2/RNTI cd14..."
    DONE = "[NR_RRC] [UL] (cellID bc614e, UE ID 2 RNTI bb2f) Received RRCReconfigurationComplete"

    @staticmethod
    def got(n, expected, nxt, waiting, ue=2):
        return f"[PDCP]   [e2e-ts srb1-sn] UE {ue} received number {n}, expected {expected}, next to deliver {nxt}, waiting {waiting}"

    def case(self, *lines):
        return p5_late.evaluate("\n".join(lines))

    def test_confirmed(self):
        ok, txt = self.case(self.got(6, 6, 7, 0), self.HO, "[F1AP]   [e2e-ts srb1-sn] UE 2 dropped number 7",
                            self.got(3, 3, 4, 0, ue=1), self.got(8, 7, 7, 2), self.got(9, 7, 7, 3))
        self.assertTrue(ok, txt)
        self.assertIn("2 messages (8 to 9), 2 of them kept", txt)

    def test_second_handover_and_two_drops(self):
        ok, txt = self.case(self.HO, self.DONE, self.HO, "[e2e-ts srb1-sn] UE 2 dropped number 7",
                            "[e2e-ts srb1-sn] UE 2 dropped number 8", self.got(9, 7, 7, 3))
        self.assertTrue(ok, txt)
        self.assertTrue(txt.startswith("handover 2: the CU dropped number 7, 8"), txt)

    def test_not_confirmed(self):
        drop = "[e2e-ts srb1-sn] UE 2 dropped number 7"
        for lines, want in (((self.HO, self.DONE), "no late message of UE2 in 1 handovers"),
                            ((self.HO, drop), "lost before the CU"),
                            ((self.HO, drop, self.got(7, 7, 8, 0)), "after PDCP"),
                            ((self.HO, drop, self.got(7, 7, 8, 0), self.DONE), "no fault in this handover")):
            ok, txt = self.case(*lines)
            self.assertFalse(ok, txt)
            self.assertIn(want, txt)

    def test_number_after_4095(self):
        ok, txt = self.case(self.HO, "[e2e-ts srb1-sn] UE 2 dropped number 1", self.got(2, 4097, 4097, 2))
        self.assertTrue(ok, txt)

    def fixed(self, *lines, want=1):
        return p5_late.evaluate_fix("\n".join(lines), want)

    def test_fix(self):
        drop = "[F1AP]   [e2e-ts srb1-sn] UE 2 dropped number 7"
        dropped = (self.HO, drop, self.got(8, 7, 7, 2), self.DONE, self.got(9, 9, 10, 0))
        before = (self.HO, self.got(12, 10, 10, 3), self.DONE, self.got(13, 13, 14, 0))
        normal = (self.HO, self.got(14, 14, 15, 0), self.DONE)
        ok, txt = self.fixed(*dropped, *before, *normal, want=2)
        self.assertTrue(ok, txt)
        self.assertTrue(txt.startswith("3 handovers of UE2, 2 with a lost message (1 dropped by the CU, 1 lost before the CU), 3 complete"), txt)
        for lines, want, part in (
                ((*dropped, *normal), 2, "no decision: want 2"),
                ((*dropped, self.HO, self.got(12, 10, 10, 3)), 1, "handover 2: not complete, 3 messages wait"),
                ((*normal, self.HO, self.got(17, 15, 15, 3), self.DONE), 1, "handover 2: complete, 3 messages wait")):
            ok, txt = self.fixed(*lines, want=want)
            self.assertFalse(ok, txt)
            self.assertIn(part, txt)

    def test_target_second(self):
        self.assertEqual(p5_late.target_second(1000.965), 1002)      # 1.030 s later: 1001.995
        self.assertEqual(p5_late.target_second(1000.940), 1002)      # 1.056 s later: 1001.996
        self.assertIsNone(p5_late.target_second(1000.500))


class P6(unittest.TestCase):
    ON = "1000000000.000000 [NR_PHY] \x1b[0m[e2e-ts diag] neighbour diag lines on (E2E_NEIGH_DIAG=1)"

    def log(self, folder, ue, add, *pos):
        miss = [f"{1000000000.05 + i * 0.05:.6f} [NR_PHY] neighbour PCI 1 not detected ({5 * i + 1} so far): check pos -1 | serving pos -1 "
                f"rho 0.0 ratio 0.00, search pos {p} rho 0.0 ratio 0.00" for i, p in enumerate(pos)]
        done = [] if add is None else [f"{1000000000 + add:.6f} [NR_PHY] neighbour PCI 1 ADDED: serving check pos 3420 ratio 19.22"]
        with open(os.path.join(folder, f"ue{ue}.log"), "w") as f:
            f.write("\n".join([self.ON, *miss, *done]) + "\n")

    def test_start(self):
        with tempfile.TemporaryDirectory() as base:
            d = os.path.join(base, "01-new")
            os.mkdir(d)
            self.log(d, 1, 0.32, -1, 55, -1, -1, -1, -1, 77)     # 0.05 to 0.30 s count, the check after ADDED not
            self.log(d, 2, None, *[-1] * 5, *[9] * 20)           # only the first 0.6 s
            self.assertEqual(p6_start.start(d)["state"], "invalid")      # no file "observed": the lab did not start
            open(os.path.join(d, "observed"), "w").close()
            r = p6_start.start(d)
            self.assertEqual((r["cu"], r["state"], r["add2"], r["checks"], r["false"]), ("new", "failed", None, 6 + 11, 1 + 6))
            self.assertAlmostEqual(r["add1"], 0.32, places=4)

    @staticmethod
    def rows(cu, n, failed, false, invalid=0):
        return [dict(cu=cu, state="invalid" if i < invalid else "failed" if i < invalid + failed else "ok", add1=0.5, add2=0.7, checks=22,
                     false=false[i % len(false)]) for i in range(n)]

    def test_decision(self):
        same = [1, 0, 2, 0]
        for new, old, want in (
                (self.rows("new", 20, 1, same), self.rows("old", 20, 1, same), "P6 ok"),
                (self.rows("new", 20, 5, same), self.rows("old", 20, 0, same), "worse: failed starts"),
                (self.rows("new", 20, 3, same), self.rows("old", 20, 1, same), "P6 ok"),
                (self.rows("new", 20, 0, [3, 2, 4]), self.rows("old", 20, 0, same), "worse: false hits"),
                (self.rows("new", 20, 0, same, invalid=6), self.rows("old", 20, 0, same), "too few starts")):
            self.assertIn(want, p6_start.evaluate(new + old, 20)[-1])
        self.assertAlmostEqual(p6_start.fisher(5, 20, 0, 20), 0.0236, places=3)
        self.assertAlmostEqual(p6_start.fisher(3, 11, 7, 210), 0.0092, places=3)     # the runs until 14 Dec


class P7(unittest.TestCase):
    """Feedback of data blocks: the lines of oai-du-harq-log.patch and oai-ue-harq-log.patch."""
    T = 1797247000.0

    def logs(self, kinds):
        """One feedback of two blocks (or one) for each item, every 20 ms. Returns (ue text, du text)."""
        ue, du = [], []
        for i, k in enumerate(kinds):
            t, f = self.T + 0.02 * i, 2 * i % 1024
            line = lambda dt, txt: f"\x1b[0m\x1b[32m{t + dt:.6f} [NR_MAC] [e2e-ts harq] {txt}\x1b[0m"   # noqa: E731
            two = k != "alone, silent"
            for nr in (1, 2) if two else (1,):
                du.append(line(nr / 1e4, f"tx {f}.{nr} UE b2a5 pid {nr} round 0 ndi 1 fb {f}.8 nr {nr} tbs 400 srb1 {300 if nr == 2 else 0}"))
                if not (k == "second missed" and nr == 2 or k in ("first missed", "alone, silent") and nr == 1):
                    ue.append(line(nr / 1e4, f"grant {f}.{nr} UE b2a5 pid {nr} new 1 fb {f}.8 nr {nr}"))
            bits, value = {"ok": (2, 3), "second missed": (1, 1), "first missed": (2, 2), "not decoded": (2, 1), "alone, silent": (0, 0)}[k]
            if bits:
                ue.append(line(.004, f"send {f}.8 UE b2a5 bits {bits} value {value}"))
            for nr in (1, 2) if two else (1,):
                ack = 1 if k in ("ok", "second missed", "alone, silent") else value >> (nr - 1) & 1
                du.append(line(.0041, f"rx {f}.8 UE b2a5 bits {2 if two else 1} bit {nr} pid {nr} ack {ack} conf 1 ok {ack}"))
        return "\n".join(ue), "\n".join(du)

    def test_one_signal(self):
        ok, txt, info = p7_harq.evaluate(*(lambda u, d: (u, [d, ""]))(*self.logs((["ok"] * 9 + ["second missed", "first missed", "not decoded"]) * 100)))
        self.assertTrue(ok, txt)      # 1200 feedbacks = 24 s: each frame number comes 2 or 3 times
        self.assertIn("2400 blocks for UE2, 200 grants missed, 100 blocks wrongly counted as delivered: one signal for two blocks 100", txt)
        self.assertIn("missed grant, block 1 of 2 in its feedback: 100, of these counted as delivered 0", info)
        self.assertIn("missed grant, block 2 of 2 in its feedback: 100, of these counted as delivered 100", info)
        self.assertEqual(sum("LOST RRC message" in x for x in info), 100)

    def test_other_cause_and_no_decision(self):
        u, d = self.logs(["ok", "alone, silent"] * 50 + ["ok"])
        ok, txt, _ = p7_harq.evaluate(u, ["", d])
        self.assertFalse(ok)
        self.assertIn("UE2 sent nothing 50", txt)
        u, d = self.logs(["second missed", "ok"] * 5)
        self.assertIn("no decision", p7_harq.evaluate(u, [d, ""])[1])

    def test_blocks_after_the_handover_do_not_count(self):
        u, d = self.logs(["second missed", "ok"] * 40)
        u = "\n".join(u.splitlines()[:10])
        self.assertLess(len(p7_harq.blocks(p7_harq.parse(u), [p7_harq.parse(d)])), 10)

    def fix(self, bad, late, n=400, reading=True):
        """n times: a block in the SIB1 slot and the next block of the same process. bad: "no", "repeat" or "size" (warning line)."""
        ue, du, rt = [], [], []
        for i in range(n):
            t, f = self.T + 0.02 * i, 2 * i % 1024
            if reading:
                ue.append(f"{t + .001:.6f} [NR_MAC] Got NACK on NR-BCCH-DL-SCH-Message (SIB1)")
            for k, (at, ndi) in enumerate(((f"{f}.0", 1), (f"{f}.5", 0))):
                new = 0 if k and bad == "repeat" else 1
                if k and bad == "size":
                    ue.append(f"{t + .0025:.6f} [NR_MAC] NDI indicates re-transmission but computed TBS 400 doesn't match with what previously stored 300")
                du.append(f"{t + k * .0025:.6f} [NR_MAC] [e2e-ts harq] tx {at} UE b2a5 pid 3 round 0 ndi {ndi} fb {f}.8 nr 1 tbs 400 srb1 0")
                ue.append(f"{t + k * .0025:.6f} [NR_MAC] [e2e-ts harq] grant {at} UE b2a5 pid 3 new {new} fb {f}.8 nr 1")
            for j in range(20):
                rt.append({"lost": "false", "timestamps": {"server": {"send": {"wall": int((t + j / 1000) * 1e9)}}}, "delay": {"receive": (43 if j < late else 5) * 10**6}})
        return p7_harq.evaluate_fix("\n".join(ue), ["\n".join(du), ""], {"round_trips": rt + [{"lost": "true"}]})

    def test_fix(self):
        ok, txt, _ = self.fix("no", 0)
        self.assertTrue(ok, txt)
        self.assertIn("0 of 800 new blocks", txt)
        for bad in ("repeat", "size"):
            ok, txt, _ = self.fix(bad, 0)
            self.assertFalse(ok)
            self.assertIn("reads SIB1: 400 of 400;", txt)
        self.assertFalse(self.fix("no", 1)[0])                       # 5 % late packets
        for kw in ({"n": 200}, {"reading": False}):
            ok, txt, _ = self.fix("no", 0, **kw)
            self.assertFalse(ok)
            self.assertIn("no decision", txt)


if __name__ == "__main__":
    unittest.main()
