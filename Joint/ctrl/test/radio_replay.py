#!/usr/bin/env python3
"""Replay of the radio rules (joint_rules/radio.py) on recorded runs: the decisions must be equal to the decision log of the
xApp. No lab. Two levels:
  A  input = the values in the decision log itself: checks the rules.
  B  input = ran.csv and ran_state.csv (ctrl.csv, ctrl_state.csv) through radio_inputs.py, as in the joint controller:
     checks the rules and the input together.
The logs hold the UL SNR rounded to 0.1 dB. A logged value equal to the limit (10.0 dB) can be 9.95 to 10.05 dB, so the
log does not tell on which side it is. Level A takes the side from the xApp row (its degradation rule reports or moves =
below). Level B does not: it shows the effect of the rounding on the joint controller.
Compared per UE and second: action before the stability check (policy), target, cause, blocked_by, action. Also the
rule and the reason text, except in rows in which the load rule of the xApp reports (it only reports, not copied).
The values of the rules come from the header of each decision log. Runs of before the degradation rule: rule off.
Runs in which the load rule could move a UE (load=1 without load_moves=0) are left out.
REPLAY_<NAME>=<value> (for example REPLAY_DEG_UL_SNR_DB=10.05) sets a rule value for a study.
Usage: python3 -I -B Joint/ctrl/test/radio_replay.py <run folder>..."""
import collections
import csv
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_here, "..", "..", "..", "Core", "ctrl"), os.path.join(_here, "..")):
    sys.path.insert(0, _p)
import jconfig                                 # noqa: E402
import radio_inputs                            # noqa: E402
from joint_rules import radio                     # noqa: E402
from snapshot import Pending                   # noqa: E402

CONFIRM_S = 10   # config.h HO_CONFIRM_S


def num(x):
    return None if x in ("", None) else float(x)


def load(run):
    for p in ("ctrl", "ran"):
        f = os.path.join(run, f"{p}_decide.csv")
        if os.path.exists(f):
            lines = open(f).read().splitlines()
            head = next((ln for ln in lines if ln.startswith("# settings:")), "")
            kv = dict(x.split("=") for x in head.split() if "=" in x)
            rows = list(csv.DictReader(ln for ln in lines if not ln.startswith("#")))
            return p, kv, rows
    return None, {}, []


def settings(kv):
    name = {"E2E_RAN_HOLD_S": "hold_s", "E2E_RAN_FAIL_BLOCK_S": "fail_block_s"}
    cfg = jconfig.load_radio(lambda n: os.environ.get("REPLAY_" + n[4:]) or kv.get(name.get(n, n[4:].lower())))
    if "deg_ul_snr_db" not in kv:
        cfg["deg_ul_snr_db"] = float("-inf")
    return cfg


class Pend:
    """Handover requests of the recorded run (column sent) and their result from the serving DU (act.c
    act_check_pending). The xApp sends just after the window, so a request is a little younger than its row."""
    def __init__(self):
        self.req = {}

    def step(self, u, t, serving, stab, cfg):
        r = self.req.get(u)
        if r is None:
            return None
        if serving == r[0] or t - r[1] > CONFIRM_S:
            stab.note_outcome(serving != r[0], r[0], t, cfg)
            del self.req[u]
            return None
        return Pending("MOVE", r[1], "wait")


amb = [0]   # rows of level A with an SNR equal to the limit, taken as below


def level_a(rows, cfg):
    """(t, ue) -> decision, from the values in the decision log."""
    mem, stab, pend, out, last = {}, {}, Pend(), {}, {}
    by_t = collections.OrderedDict()
    for r in rows:
        by_t.setdefault(int(r["t_unix"]), []).append(r)
    for t, rs in by_t.items():
        met, serving, pd = {}, {}, {}
        for r in rs:
            u, on = f"ue{r['cu_ue_id']}", int(r["s_on_du"])
            if u not in mem or (on <= last[u][1] and r["du"] == last[u][0]):   # the xApp lost the UE and found it again
                mem[u], stab[u] = radio.RadioMem(), radio.RadioStab()
            last[u] = (r["du"], on)
            serving[u] = f"du{r['du']}"
            snr = num(r.get("ul_snr_med"))
            if snr == cfg["deg_ul_snr_db"] and r["rule"] == "degradation":
                snr -= 1e-6                  # the limit itself, rounded: below for the xApp
                amb[0] += 1
            age = num(r["nb_age_ms"])
            nb = f"du{r['nb_du']}" if r["nb_du"] else None
            met[u] = {"s_on_du": on, "srv_rsrp": num(r["srv_rsrp_dbm"]), "nb_du": nb, "nb_rsrp": num(r["nb_rsrp_dbm"]),
                      "nb_age_s": None if age is None else age / 1000, "nb_seq": int(r["n_reports"]),
                      "ul_snr": snr, "ul_mcs": num(r.get("ul_mcs_med"))}
            pd[u] = pend.step(u, t, serving[u], stab[u], cfg)
        for d in radio.run(radio_inputs.snapshot(t, met, serving, pd), mem, stab, cfg):
            out[t, d["ue"]] = d
        note_sent(rs, pend, t)
    return out


def note_sent(rs, pend, t):
    for r in rs:
        if r["sent"] == "1":
            pend.req[f"ue{r['cu_ue_id']}"] = (f"du{r['target_du']}", t + 0.01)


def level_b(run, p, rows, cfg):
    """The same from the two files of the xApp that the joint controller reads."""
    tail = radio_inputs.RadioTail(os.path.join(run, f"{p}.csv"), os.path.join(run, f"{p}_state.csv"))
    st, mem, stab, pend, out = radio_inputs.RadioState(), {}, {}, Pend(), {}
    sent = {}
    for r in rows:
        sent.setdefault(int(r["t_unix"]), []).append(r)
    for t, ran, state in tail.read():
        met, serving, new = st.window(t, ran, state)
        for u in new:
            mem[u], stab[u] = radio.RadioMem(), radio.RadioStab()
        pd = {u: pend.step(u, t, serving[u], stab[u], cfg) for u in met}
        for d in radio.run(radio_inputs.snapshot(t, met, serving, pd), mem, stab, cfg):
            out[t, d["ue"]] = d
        note_sent(sent.get(t, []), pend, t)
    return out


def compare(rows, out, show, tag):
    """(rows, rows with a different decision, rows with a different text, moves of the xApp, the same moves)"""
    bad = txt = moves = same = 0
    for r in rows:
        k = (int(r["t_unix"]), f"ue{r['cu_ue_id']}")
        d = out.get(k)
        want = (r["policy"], f"du{r['target_du']}" if r["target_du"] else "", r["cause"], r["blocked_by"], r["action"])
        got = None if d is None else (d["action"], d["target"], d["cause"], d["blocked_by"],
                                      "STAY" if d["blocked_by"] else d["action"])
        moves += r["action"] == "MOVE"
        same += r["action"] == "MOVE" and got == want
        if got != want:
            bad += 1
            if bad <= show:
                print(f"     {tag} t={r['t_rel_s']} {k[1]}: xApp {want} '{r['reason']}' | copy {got} '{d and d['reason']}'")
        elif r["rule"] != "load" and (r["rule"], r["reason"]) != (d["rule"], d["reason"]):
            txt += 1
    return len(rows), bad, txt, moves, same


def main():
    tot = {"A": [0] * 5, "B": [0] * 5}
    used = skipped = 0
    for run in sys.argv[1:]:
        p, kv, rows = load(run)
        n = os.path.basename(run.rstrip("/"))
        if not rows or (kv.get("load") == "1" and kv.get("load_moves") != "0"):
            skipped += 1
            print(f"{n}: left out ({'no decisions' if not rows else 'the load rule can move'})")
            continue
        used += 1
        cfg = settings(kv)
        line = []
        for lv, out in (("A", level_a(rows, cfg)), ("B", level_b(run, p, rows, cfg))):
            c = compare(rows, out, 3, lv)
            tot[lv] = [a + b for a, b in zip(tot[lv], c)]
            line.append(f"{lv}: {c[1]} of {c[0]} decisions different, text {c[2]}, moves {c[4]}/{c[3]}")
        print(f"{n}: " + " | ".join(line))
    print(f"\n{used} runs, {skipped} left out; level A: {amb[0]} rows with the SNR at the limit, taken as below")
    for lv, c in tot.items():
        print(f"{lv}: {c[0]} decisions, {c[1]} different; reason text different in {c[2]}; moves {c[4]} of {c[3]} the same")
    return int(any(c[1] for c in tot.values()))


if __name__ == "__main__":
    sys.exit(main())
