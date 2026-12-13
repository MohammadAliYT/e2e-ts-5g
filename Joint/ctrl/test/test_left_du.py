#!/usr/bin/env python3
"""Unit tests of the noise input (noise.py) and of the block of the left DU (joint_rules/left_du.py),
and of the margins of share_du.py. No lab.
Usage: python3 -I -B Joint/ctrl/test/test_left_du.py"""
import os
import sys
import tempfile
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "..", "Core", "ctrl"), os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import noise                        # noqa: E402
from joint_rules import left_du, share_du     # noqa: E402

CFG = {"noise_db": 6, "noise_s": 5, "left_block_s": 60, "deg_block_s": 300}


class FakeNoise:
    def __init__(self, v, quiet=7.0):
        self.v, self.q = v, quiet

    def now(self, du, t):
        return self.v

    def quiet(self, du):
        return self.q


def mem(v, quiet=7.0):
    n = FakeNoise(v, quiet)
    return n, left_du.LeftDuMem(n, CFG)


class Block(unittest.TestCase):
    def test_noise_block_has_no_time_limit_and_ends_5_s_after_the_noise(self):
        n, m = mem(30.0)
        m.set_block("du2", 100, -5, CFG)
        self.assertGreater(m.block_left("du2", 1000), 0)
        self.assertEqual(m.block_left("du1", 1000), 0)
        self.assertIn("open at 24.0 dB", m.block_txt(5, 1000))
        n.v = 24.0
        self.assertGreater(m.block_left("du2", 1001), 0)
        self.assertGreater(m.block_left("du2", 1005), 0)
        n.v = 24.1                          # noise again: the 5 s start again
        self.assertGreater(m.block_left("du2", 1005.5), 0)
        n.v = 7.0
        self.assertGreater(m.block_left("du2", 1006), 0)
        self.assertEqual(m.block_left("du2", 1011), 0)

    def test_no_noise_and_new_cell_not_weaker_no_block(self):
        for gap, blocked in ((3, False), (0, False), (-1, True)):
            _, m = mem(8.0)
            m.set_block("du2", 100, gap, CFG)
            self.assertEqual(m.block_left("du2", 101) > 0, blocked)

    def test_noise_blocks_also_when_the_new_cell_is_stronger(self):
        _, m = mem(30.0)
        m.set_block("du2", 100, 3, CFG)
        self.assertGreater(m.block_left("du2", 101), 0)

    def test_timer_without_data_doubles_once_per_handover(self):
        _, m = mem(None, None)
        t = 100
        for want in (60, 120, 240, 300, 300):
            for k in range(8):              # the rule asks each second while the handover waits for the hold
                m.set_block("du2", t + k, -5, CFG)
            self.assertEqual(m.block_left("du2", t + 7), want)
            t += 7 + want
            self.assertEqual(m.block_left("du2", t), 0)
            t += 10
        m.set_block("du2", t + 60, -5, CFG)     # the return was good for more than 60 s: the first value again
        self.assertEqual(m.block_left("du2", t + 60), 60)

    def test_noise_data_stop_timer_counts(self):
        n, m = mem(30.0)
        m.set_block("du2", 100, -5, CFG)
        n.v = None
        self.assertEqual(m.block_left("du2", 130), 30)
        self.assertEqual(m.block_left("du2", 160), 0)


class Margins(unittest.TestCase):
    def test_join_and_leave(self):
        def play(**du):
            ents = {u: type("E", (), {"serving": d})() for u, d in du.items()}
            return share_du.margins(type("S", (), {"entities": ents})(), {"join_margin_db": 0, "leave_margin_db": 8})
        self.assertEqual(play(ue1="du1", ue2="du2"), {"ue1": 0, "ue2": 0})
        self.assertEqual(play(ue1="du2", ue2="du2"), {"ue1": 8})
        self.assertEqual(play(ue1="du1"), {})


class Input(unittest.TestCase):
    def test_file(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "du2"))
            p, n = os.path.join(d, "du2", "nrL1_stats.log"), noise.Noise(d, 100, 120)

            def write(text, t):
                with open(p, "w") as f:
                    f.write(text)
                os.utime(p, (t, t))
                n.read(t)
            for t, v in ((100, 7.3), (101, 6.9), (102, 7.1), (121, 30.6)):
                write(f"avg_I0 = 40 dB\nPRACH I0 = {v} dB\n", t)
            self.assertEqual((n.now("du2", 121), n.quiet("du2"), n.now("du1", 121), n.quiet("du1")), (30.6, 7.1, None, None))
            write("avg_I0 = 40 dB\n", 122)            # the DU writes at this moment: the last value stays
            self.assertEqual(n.now("du2", 122), 30.6)
            self.assertIsNone(n.now("du2", 127.1))    # old file


if __name__ == "__main__":
    unittest.main()
