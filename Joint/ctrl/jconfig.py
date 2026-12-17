"""Configuration of the joint controller: the values of the core controller (Core/ctrl/config.py, not changed) and these:

  E2E_ECHO_RULE=on       C1 needs a slow echo of PSA-A too (joint_rules/core_rules.py). off only for tests
  E2E_ECHO_MS=2, E2E_ECHO_N=2, E2E_ECHO_MAX_AGE_S=3   slow echo: more than ECHO_MS above its median of the first 20 s, in
                         ECHO_N echoes in a row (one per second); older echoes do not count
  Rules of 13 Dec 2026 (Ali), each with its own switch, on | off (default off):
  E2E_EARLY_HO           handover of UE2 when it is late, the echo is fast and the UL SNR is below EARLY_SNR_DB (joint_rules/late.py)
      E2E_EARLY_SHARE_PCT=80, E2E_EARLY_WIN_S=5, E2E_EARLY_SNR_DB=13, E2E_EARLY_WINDOWS=2
  E2E_FAST_PSA           2 s reaction of C1 and C2 (notes/phase5-fast-reaction-2s.md): the three values of _FAST together, because
                         with a faster C1 alone UE2 leaves a full PSA-A before UE1
      E2E_C1_WINDOWS_NO_ECHO=3   C1 without echo data, or with a weak radio (handover.py fast_guard)
  E2E_ECHO_RETURN        C4: return of UE2 with the echo (joint_rules/core_rules.py)
  E2E_NOISE_BLOCK        block of a DU that a UE left because of its uplink: until its noise is gone, not 300 s (joint_rules/left_du.py)
      E2E_NOISE_DB=6, E2E_NOISE_S=5, E2E_LEFT_BLOCK_S=60
      E2E_L1_DIR         folder with du1/ and du2/nrL1_stats.log (default results/f1-smoke)
  E2E_RADIO_C3           C3 waits while the uplink of UE2 is bad or its link is lost (joint_rules/core_rules.py)
  E2E_SHARE_DU           join early, leave late: margin of the coverage rule by the DU of the other UE (joint_rules/share_du.py)
      E2E_JOIN_MARGIN_DB=0, E2E_LEAVE_MARGIN_DB=8
  E2E_TARGET_CHECK       (14 Dec 2026, Ali) no move to a PSA-B with lost echoes; C1 only to a PSA-B that is ECHO_MS faster (joint_rules/core_rules.py)
  E2E_UE1_C3             (16 Dec 2026, Ali) C3 for UE1: UE1 leaves a PSA that gets none of its packets and whose echo is lost
                         (joint_rules/core_rules.py). Case ml-r19: N9 of PSA-B cut, UE1 on PSA-B, 100 % loss for 21 s
  E2E_LATE_SNR_FAST      (16 Dec 2026, Ali) condition 3 of the late handover with the SNR of the last second, not the median of 5 s
                         (joint_rules/late.py): last SNR below EARLY_SNR_DB, or a fall of LATE_DROP_DB in 3 s to below LATE_DROP_MAX_DB
      E2E_LATE_DROP_DB=6, E2E_LATE_DROP_MAX_DB=25
  E2E_ML_ADVICE          (16 Dec 2026, Ali; mode joint-ml) a warning of the ML advisor makes the late handover and C1 of UE2 faster
                         (joint_rules/ml_advice.py). E2E_ML_FILE: advice file (default <E2E_RUN_DIR>/ml_advice.csv)
  E2E_CMD                command pipe of the xApp (default /tmp/e2e_ctrl.cmd)
  E2E_POLICY is not used: this program is the mode joint.

Radio rules (_RADIO): values and limits of Controller/xapp/e2e_ctrl/config.h and decide/decide_cfg.c, same variables E2E_<NAME>,
except the hold and the block after a failed handover: E2E_RAN_HOLD_S and E2E_RAN_FAIL_BLOCK_S, because E2E_HOLD_S and
E2E_FAIL_BLOCK_S are the values of the PSA changes."""
import os
import sys

import config

# name, start value, limits, integer
_RADIO = (("cov_margin_db", "3", 0, 30, False), ("cov_max_age_s", "2", 0.1, 10, False), ("cov_reports", "2", 1, 10, True),
          ("ran_hold_s", "10", 0, 300, False), ("ran_fail_block_s", "30", 0, 600, False),
          ("deg_ul_snr_db", "10", -10, 40, False), ("deg_windows", "2", 1, 10, True),
          ("ran_confirm_s", "10", 1, 60, False), ("deg_max_gap_db", "6", 0, 30, False), ("deg_block_s", "300", 0, 600, False))
_SWITCHES = (("echo_rule", "on"), ("early_ho", "off"), ("fast_psa", "off"), ("echo_return", "off"), ("noise_block", "off"),
             ("radio_c3", "off"), ("share_du", "off"), ("target_check", "off"), ("ue1_c3", "off"),
             ("ml_advice", "off"), ("late_snr_fast", "off"))
_FAST = {"E2E_C1_WINDOWS": "2", "E2E_C2_WIN_S": "2", "E2E_C2_WINDOWS": "1"}
_NUM = (("echo_ms", "2"), ("echo_n", "2"), ("echo_max_age_s", "3"), ("early_share_pct", "80"), ("early_snr_db", "13"),
        ("early_win_s", "5"), ("early_windows", "2"), ("c1_windows_no_echo", "3"), ("noise_db", "6"), ("noise_s", "5"),
        ("left_block_s", "60"), ("join_margin_db", "0"), ("leave_margin_db", "8"), ("late_drop_db", "6"), ("late_drop_max_db", "25"))
_INT = ("echo_n", "early_windows", "c1_windows_no_echo")


def load_radio(get=None):
    """Values of the radio rules: dict name -> number. get: name of a variable -> text or None (default: environment)."""
    get = get or os.environ.get
    cfg = {}
    for k, d, lo, hi, want_int in _RADIO:
        name = "E2E_" + k.upper()
        try:
            v = float(get(name) or d)
        except ValueError:
            sys.exit(f"joint_ctrl: {name} is not a number")
        if not lo <= v <= hi or (want_int and v != int(v)):
            sys.exit(f"joint_ctrl: {name}={v:g} must be {'an integer ' if want_int else ''}from {lo:g} to {hi:g}")
        cfg[k] = int(v) if want_int else v
    return cfg


def load():
    """Returns (cfg, flows) as config.load()."""
    own = {}
    for k, d in _SWITCHES:
        own[k] = config.env("E2E_" + k.upper(), d)
        if own[k] not in ("off", "on"):
            sys.exit(f"joint_ctrl: E2E_{k.upper()} must be off or on")
    if own["echo_rule"] == "off" and "on" in (own["early_ho"], own["fast_psa"], own["echo_return"], own["target_check"],
                                             own["ue1_c3"], own["ml_advice"]):
        sys.exit("joint_ctrl: E2E_EARLY_HO, E2E_FAST_PSA, E2E_ECHO_RETURN, E2E_TARGET_CHECK, E2E_UE1_C3 and E2E_ML_ADVICE need "
                 "the echo rule")
    for k, d in _NUM:
        own[k] = float(config.env("E2E_" + k.upper(), d))
        if k in _INT:
            own[k] = int(own[k])
    radio = load_radio()
    if own["fast_psa"] == "on":
        for k, d in _FAST.items():
            os.environ.setdefault(k, d)
    os.environ["E2E_POLICY"] = "rules"          # the core part decides
    cfg, flows = config.load()
    if cfg["delay_rule"] != "min":
        sys.exit("joint_ctrl: E2E_DELAY_RULE must be min")
    cfg.update(own, policy="joint", radio_names=tuple(radio), **radio)
    return cfg, flows
