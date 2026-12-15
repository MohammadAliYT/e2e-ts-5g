#!/usr/bin/env python3
"""Unit tests of handover.Radio.ue2_bad, the radio state that E2E_RADIO_C3 uses to hold rule C3. No lab.
Cases of 15 Dec (notes/phase6-joint-controller.md section 5.1): the rows of UE2 stop (LOST_S), or they continue with
the last good SNR and 0 UL Mbit/s (lab test c3-link-lost).
Usage: python3 -I -B Joint/ctrl/test/test_ue2_bad.py"""
import os
import sys
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "..", "Core", "ctrl"), os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import handover                     # noqa: E402


def radio(sec, t, snr, ul):
    """A Radio without files: only the values that ue2_bad reads."""
    r = handover.Radio.__new__(handover.Radio)
    r.cfg = {"deg_ul_snr_db": 10.0}
    r.sec, r.ue2_t, r.ue2_snr, r.ue2_ul = sec, t, snr, ul
    return r


class Ue2Bad(unittest.TestCase):
    def test_good_link(self):
        self.assertEqual(radio(50, 50, 33.0, 0.33).ue2_bad(), "")

    def test_no_rows_yet(self):
        self.assertEqual(radio(None, None, None, None).ue2_bad(), "")

    def test_rows_stop_1_s(self):     # joint-story-joint-new-20261215-062704
        self.assertIn("no radio link of UE2 for 1 s", radio(77, 76, 14.9, 0.1).ue2_bad())

    def test_rows_go_on_without_ul(self):     # c3-link-lost-joint-new-20261215-105626: SNR frozen at 33 dB
        self.assertEqual(radio(41, 41, 33.054, 0.0).ue2_bad(), "no UL data of UE2 in the last second")

    def test_ul_unknown(self):     # empty value = not known, never 0
        self.assertEqual(radio(41, 41, 33.0, None).ue2_bad(), "")

    def test_low_snr(self):
        self.assertIn("last UL SNR of UE2 8.0 dB", radio(41, 41, 8.0, 0.3).ue2_bad())


if __name__ == "__main__":
    unittest.main()
