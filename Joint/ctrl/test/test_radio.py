#!/usr/bin/env python3
"""Unit tests of the radio input of the joint controller (radio_inputs.py) and of its configuration. Synthetic files; no
lab. The rules have stronger checks: radio_fuzz.py (against the C code) and radio_replay.py (against recorded runs).
Usage: python3 -I -B Joint/ctrl/test/test_radio.py"""
import contextlib
import io
import os
import sys
import tempfile
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "..", "Core", "ctrl"), os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import handover               # noqa: E402
import jconfig                # noqa: E402
import radio_inputs           # noqa: E402
from joint_rules import radio  # noqa: E402

RAN = "t_unix,du,rnti,cu_ue_id,dl_mbps,ul_mbps,ul_mcs,pusch_snr,srv_rsrp_dbm,nb_pci,nb_rsrp_dbm,nb_age_ms,n_meas_cu"
STATE = "t_unix,cu_ue_id,du,rnti,ho_count,s_on_du"


def ran(t, snr, du=2, pci=0, srv=-41, nb=-46, ul=0.3, meas=1):
    return f"{t},{du},ab{du},2,0.3,{ul},10.0,{snr},{srv},{pci},{nb},100,{meas}\n"


def state(t, on, du=2, ho=0):
    return f"{t},2,{du},ab{du},{ho},{on}\n"


class Input(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.p = [os.path.join(self.d.name, n) for n in ("ran.csv", "ran_state.csv")]
        self.add(0, RAN + "\n")
        self.add(1, STATE + "\n")
        self.tail, self.st = radio_inputs.RadioTail(*self.p), radio_inputs.RadioState()

    def tearDown(self):
        self.d.cleanup()

    def add(self, i, text):
        with open(self.p[i], "a") as f:
            f.write(text)

    def step(self):
        return [self.st.window(*x) for x in self.tail.read()]

    def test_a_second_is_complete_only_with_its_state_row(self):
        self.add(0, ran(100, 20.0))
        self.assertEqual(self.step(), [])
        row = state(100, 1)
        self.add(1, row[:5])                  # half a line
        self.assertEqual(self.step(), [])
        self.add(1, row[5:])
        (met, serving, new), = self.step()
        self.assertEqual((serving, new, met["ue2"]["nb_du"], met["ue2"]["ul_snr"]), ({"ue2": "du2"}, {"ue2"}, "du1", 20.0))

    def test_median_over_five_windows_with_traffic_and_clear_at_a_handover(self):
        for k, (snr, ul) in enumerate(((20, 0.3), (5, 0.3), (6, 0.3), (99, -0.3), (7, 0.3), (8, 0.3), (9, 0.3))):
            self.add(0, ran(100 + k, snr, ul=ul))
            self.add(1, state(100 + k, k + 1))
        self.assertEqual(self.step()[-1][0]["ue2"]["ul_snr"], 7)      # 5 6 7 8 9; the window without traffic is left out
        self.add(0, ran(107, 28, du=1, pci=0))                        # the last report is from before the handover
        self.add(1, state(107, 1, du=1, ho=1))
        met, serving, new = self.step()[0]
        self.assertEqual((met["ue2"]["ul_snr"], met["ue2"]["nb_du"], serving["ue2"], new), (28, None, "du1", set()))

    def test_bad_uplink_gives_a_handover_after_the_hold(self):
        cfg, mem, stab, out = jconfig.load_radio(lambda _: None), radio.RadioMem(), radio.RadioStab(), []
        for k in range(12):
            self.add(0, ran(100 + k, 9.0))
            self.add(1, state(100 + k, k + 1))
            for t, r, s in self.tail.read():
                met, serving, _ = self.st.window(t, r, s)
                out += radio.run(radio_inputs.snapshot(t, met, serving, {}), {"ue2": mem}, {"ue2": stab}, cfg)
        self.assertEqual(out[0]["action"], "STAY")
        self.assertEqual((out[1]["action"], out[1]["target"], out[1]["blocked_by"]),
                         ("MOVE", "du1", "hold after serving DU change"))
        self.assertEqual((out[9]["action"], out[9]["cause"], out[9]["blocked_by"]), ("MOVE", "degradation", ""))


class CommandPipe(unittest.TestCase):
    """handover.Pipe on a real named pipe, opened as the xApp does (act/cmd_fifo.c)."""
    def test_send_and_results(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cmd")
            p, out = handover.Pipe(path), io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertFalse(p.send("ue2", "du1", 10.0))       # no pipe
                os.mkfifo(path)
                self.assertFalse(p.send("ue2", "du1", 10.0))       # pipe without a reader: no blocking
            self.assertIn("ENXIO", out.getvalue())
            self.assertIsNone(p.check("ue2", "du2", 11.0, 10))
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            self.assertTrue(p.send("ue2", "du1", 10.0))
            self.assertEqual(os.read(fd, 64), b"ho 2 1\n")
            os.close(fd)
            self.assertEqual(p.check("ue2", "du2", 11.0, 10).status, "wait")
            self.assertEqual(p.check("ue2", None, 12.0, 10).status, "wait")
            self.assertEqual(p.check("ue2", "du1", 13.0, 10).status, "confirmed")
            self.assertIsNone(p.check("ue2", "du1", 14.0, 10))
            p.req["ue2"] = ("du2", 20.0)
            self.assertEqual(p.check("ue2", "du1", 30.1, 10).status, "failed")


class Config(unittest.TestCase):
    def test_hold_of_the_radio_has_its_own_name(self):
        env = {"E2E_HOLD_S": "99", "E2E_FAIL_BLOCK_S": "99"}
        self.assertEqual([jconfig.load_radio(env.get)[k] for k in ("ran_hold_s", "ran_fail_block_s")], [10, 30])
        self.assertEqual(jconfig.load_radio({"E2E_RAN_HOLD_S": "5"}.get)["ran_hold_s"], 5)

    def test_limits(self):
        for env in ({"E2E_COV_REPORTS": "1.5"}, {"E2E_DEG_BLOCK_S": "601"}, {"E2E_DEG_WINDOWS": "x"}):
            with self.assertRaises(SystemExit):
                jconfig.load_radio(env.get)


if __name__ == "__main__":
    unittest.main()
