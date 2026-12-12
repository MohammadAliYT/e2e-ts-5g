#!/usr/bin/env python3
"""Tests of the pilot tools without the lab: python3 -B Joint/pilots/test_pilots.py"""
import os
import socket
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtpu_echo  # noqa: E402
import p1_eval    # noqa: E402
import p3_eval    # noqa: E402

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
    def result(self, n9_a, n9_b=0.1, lost=0.0):
        med = {(p, x): 0.1 for p in p3_eval.PHASES for x in "ab"}
        med["n9", "a"], med["n9", "b"] = n9_a, n9_b
        miss = {k: 0.0 for k in med}
        miss["load", "a"] = lost
        return [name for name, ok, _ in p3_eval.check(med, miss, 10) if not ok]

    def test_check(self):
        self.assertEqual(self.result(10.1), [])
        self.assertEqual(self.result(20.1), ["P3b"])          # both directions delayed
        self.assertEqual(self.result(0.1), ["P3b"])           # no effect
        self.assertEqual(self.result(10.1, n9_b=10.1), ["P3c"])
        self.assertEqual(self.result(10.1, lost=5.0), ["P3a"])


class P1(unittest.TestCase):
    def test_moves(self):
        ran = [{"t_unix": "130", "cu_ue_id": "2", "target_du": "1", "cause": "degradation", "sent": "1"},
               {"t_unix": "131", "cu_ue_id": "2", "target_du": "", "cause": "none", "sent": "0"}]
        core = [{"t": "128.5", "flow": "rob", "rule": "C1", "target": "b"}, {"t": "129.5", "flow": "cam", "rule": "", "target": ""}]
        self.assertEqual([t for t, _ in p1_eval.moves(ran, core, 100)], [28.5, 30.0])


if __name__ == "__main__":
    unittest.main()
