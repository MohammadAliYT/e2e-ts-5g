"""Configuration of the core controller (phase 5, Stage 5): values from environment variables.

The variables and their defaults are listed in core_ctrl.py. The configuration is a dict; the decision log writes it
in its header ("# name=value").
"""
import os
import sys

FLOWS = ("rob", "cam")

# rule values (name, default); the variable is E2E_<NAME>
_NUM = (("c1_low_pct", "50"), ("c1_windows", "3"), ("c4_high_pct", "70"), ("c4_probe_s", "5"),
        ("c4_dwell_s", "10"), ("hold_s", "10"), ("confirm_s", "3"), ("fail_block_s", "30"),
        ("probe_interval_s", "0.02"), ("c3_min_pct", "50"), ("c3_windows", "2"), ("rob_interval_s", "0.01"),
        ("cal_s", "20"), ("min_dl_ms", "1"), ("min_ul_ms", "3"), ("min_ul_win_s", "5"),
        ("c2_win_s", "3"), ("c2_min_pct", "95"), ("c2_windows", "2"), ("c2_min_pkts", "100"), ("c2_block_s", "60"),
        ("c2_block_max_s", "480"), ("c2_trial_s", "10"))

# Default priority level of each standardized 5QI that a flow of this lab uses (TS 23.501 Table 5.7.4-1; a lower
# value is a higher priority): 82 = delay-critical GBR (robot), 4 = GBR non-conversational video (camera).
PRIORITY_LEVEL = {82: 19, 4: 50}


def env(name, default=None):
    v = os.environ.get(name, default)
    if v is None:
        sys.exit(f"core_ctrl: environment variable {name} is not set")
    return v


def load():
    """Returns (cfg, flows): cfg = dict of all values; flows = flow -> dict(gpsi, desc, dnn, sst, sd) for act.py."""
    snssai = env("E2E_SNSSAI", "01010203")
    cfg = {
        "duration_s": float(env("E2E_CTRL_DURATION_S")),
        "window_s": float(env("E2E_WINDOW_S", "1")),
        "deadline_ms": float(env("E2E_DEADLINE_MS", "10")),
        "cam_dir": env("E2E_CAM_DIR", "ul"),
        "nef_url": env("E2E_NEF_URL", "http://127.0.0.5:8000/3gpp-traffic-influence/v1/e2e-af/subscriptions"),
        "policy": env("E2E_POLICY", "rules"),
        "delay_rule": env("E2E_DELAY_RULE", "min"),
        "flows": FLOWS,
    }
    for k, d in _NUM:
        cfg[k] = float(env("E2E_" + k.upper(), d))
    cfg["c1_windows"] = int(cfg["c1_windows"])
    cfg["c3_windows"] = int(cfg["c3_windows"])
    cfg["c2_windows"] = int(cfg["c2_windows"])
    # order of the flows (notes/phase5-stage5-two-flow.md section 3): 5QI of each flow -> default priority level
    for f in FLOWS:
        q = int(env(f"E2E_{f.upper()}_5QI", {"rob": "82", "cam": "4"}[f]))
        if q not in PRIORITY_LEVEL:
            sys.exit(f"core_ctrl: E2E_{f.upper()}_5QI={q}: no priority level in config.PRIORITY_LEVEL")
        cfg[f"{f}_5qi"] = q
    cfg["rank"] = tuple(sorted(FLOWS, key=lambda f: PRIORITY_LEVEL[cfg[f"{f}_5qi"]]))
    if cfg["policy"] not in ("rules", "stay"):
        sys.exit("core_ctrl: E2E_POLICY must be rules or stay")
    if cfg["delay_rule"] not in ("min", "share"):
        sys.exit("core_ctrl: E2E_DELAY_RULE must be min or share")
    flows = {f: {"gpsi": env(f"E2E_{f.upper()}_GPSI"), "desc": env(f"E2E_{f.upper()}_DESC"),
                 "dnn": env("E2E_DNN", "internet"), "sst": int(snssai[:2], 16), "sd": snssai[2:].lower()}
             for f in FLOWS}
    for f in FLOWS:
        cfg[f"{f}_gpsi"], cfg[f"{f}_desc"] = flows[f]["gpsi"], flows[f]["desc"]
    return cfg, flows
