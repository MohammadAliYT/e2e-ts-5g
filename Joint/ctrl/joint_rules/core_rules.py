"""Rules of the core controller (Core/ctrl/decide/rules.py, not changed) with the knowledge of the joint controller.
Each function calls the core rule and then adds its check. install() gives them to decide.run() of the core controller, only
in the process of the joint controller.

  C1 (UE2 is late: PSA change)   E2E_ECHO_RULE=on (default): only if the echo of PSA-A is slow too. UE2 is late also when only the
      radio is bad. Limit: a full PSA-A is not in the echo. If UE1 fills it, C2 moves UE1 away.
  C1 with E2E_FAST_PSA=on        2 windows instead of 3 (jconfig.py), but without echo data still c1_windows_no_echo (3).
  C4 (return of UE2 to PSA-A)    E2E_ECHO_RETURN=on: for c4_dwell_s the echo of PSA-A is fast, and the fastest probe packets on PSA-A
      are at most min_ul_ms and min_dl_ms slower than the fastest packets of UE2 on PSA-B (both over 5 s). The core rule does
      this comparison: UE2 on PSA-B is its reference, in place of the first 20 s of the run. Both use the same radio, so
      a bad radio does not block the return. The probe also sees a full PSA-A. Reason: run
      radio-then-core-core-20261213-170622, the weak radio made the DL minimum 1 ms slower and UE2 stayed on PSA-B for 100 s.
      Without echo data the reference of the first 20 s stays.
  C3 (UE2 gets too few packets: PSA fault) with E2E_RADIO_C3=on: waits while the last UL SNR of UE2 is below deg_ul_snr_db or its
      link is lost. Reason: t2-uplink-breaks of 13 Dec 2026, the link of UE2 broke and C3 changed the PSA 6 times. The radio rules
      go first. Limit: a PSA fault while the radio is bad and no better cell exists is not repaired.
  C2 (UE1 leaves a full PSA) with E2E_FAST_PSA=on: waits one window if UE2 gets too few packets on the same PSA. The PSA can be
      broken (C3 needs two windows), and UE2 goes first.
  C1, C2, C3 with E2E_TARGET_CHECK=on (Ali, 14 Dec 2026): a check of PSA-B before a move to it (the "target check" of ADR-001 section 2.4).
      No move if its last echoes are all lost. C1 also: no move if PSA-B is not at least echo_ms faster than PSA-A. The move waits; the
      count of the rule goes on, so it comes at once when PSA-B gets better. Without echo data of PSA-B: as before.
      Limit: the echo ends at the PSA. A cut or a queue on N6 behind PSA-B is not seen before the move."""
import math
from dataclasses import replace

import decide
import echo
from decide import rules as core


def ue2(snap, e, s, cfg):
    if e.serving == "b":
        return _c4(snap, e, s, cfg)
    d = core.robot(snap, e, s, cfg)
    if d["rule"] != "C1" or cfg["echo_rule"] != "on":
        return d
    state, txt = echo.state(snap.points["a"].metrics, cfg)
    if state == "low":
        return core._stay("rob", f"C1 met, but {txt}: the core path is fast, stay", "C1")
    if state == "unknown" and s.c1_streak < cfg["c1_windows_no_echo"]:
        return core._stay("rob", f"on PSA-A, {s.c1_why}; {txt} (C1 {s.c1_streak}/{cfg['c1_windows_no_echo']} without echo)")
    return dict(d, reason=f"{d['reason']}; {txt}") if d["action"] == "MOVE" else d


def _c4(snap, e, s, cfg):
    ok = echo.fast(snap.points["a"].metrics, cfg) if cfg["echo_return"] == "on" and snap.ref is not None else None
    if ok is None:
        return core.robot(snap, e, s, cfg)
    m = e.metrics
    ref = dict(snap.ref, prb_ul=m["ul_min_w"] if ok else None, prb_dl=m["dl_min_w"] if ok else None)   # None: C4 not met
    d = core.robot(replace(snap, ref=ref), e, s, cfg)
    return dict(d, reason=d["reason"].replace("probe min", f"echo of PSA-A {'fast' if ok else 'slow'}, probe min", 1)
                .replace("(ref ", "(UE2 on PSA-B ", 1))


def target_bad(snap, d, cfg):
    """Text if PSA-B is no good target for the move d, else "". A lost echo counts as slower than each other one."""
    if cfg["target_check"] != "on" or d["action"] != "MOVE":        # MOVE is always to PSA-B
        return ""
    a, b = (snap.points[x].metrics.get("echo") or [] for x in "ab")
    if len(b) < cfg["echo_n"]:
        return ""
    if all(v is None for v in b):
        return "echo of PSA-B lost"
    if d["rule"] != "C1" or len(a) < cfg["echo_n"]:
        return ""
    slow_b, fast_a = max(math.inf if v is None else v for v in b), min(math.inf if v is None else v for v in a)
    if slow_b <= fast_a - cfg["echo_ms"]:
        return ""
    return f"PSA-B is not {cfg['echo_ms']:g} ms faster (echo of PSA-B {echo.text(b)} ms, of PSA-A {echo.text(a)} ms)"


def install(mem, cfg, ue2_bad=lambda: ""):
    """mem: flow -> rule memory of this run. The order of the flows in decide.run (UE2 first) gives c3_streak of this window.
    ue2_bad: text if the radio of UE2 is bad, else "" (handover.Radio.ue2_bad)."""
    def ue2_c3(snap, e, s, c):
        d = ue2(snap, e, s, c)
        if cfg["radio_c3"] == "on" and d["rule"] == "C3" and d["action"] != "STAY" and ue2_bad():
            return core._stay("rob", f"C3 met, but {ue2_bad()}: the radio is the probable cause, stay", "C3")
        return d

    def ue1(snap, e, s, c):
        d, rob = core.camera(snap, e, s, c), snap.entities["rob"]
        if (cfg["fast_psa"] == "on" and d["rule"] == "C2" and d["action"] != "STAY" and e.serving == rob.serving
                and mem["rob"].c3_streak == 1):
            return decide._held(d, f"UE2 gets too few packets on PSA-{rob.serving.upper()} too: C3 check first")
        return d

    def checked(rule):
        def f(snap, e, s, c):
            d = rule(snap, e, s, c)
            why = target_bad(snap, d, cfg)
            return decide._held(d, why) if why else d
        return f
    decide.RULES = {"rob": checked(ue2_c3), "cam": checked(ue1)}
