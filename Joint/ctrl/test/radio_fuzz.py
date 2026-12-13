#!/usr/bin/env python3
"""Check of joint_rules/radio.py against the original C code of the xApp (radio_ref.c compiles policy.c and stability.c
without a change): random walks of one UE, the same snapshots to both; each decision with its reason must be identical.
Usage: python3 -I -B Joint/ctrl/test/radio_fuzz.py [windows] [seed]     (needs gcc; no lab)"""
import collections
import os
import random
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(here, "..", "..", "..", "Core", "ctrl"), os.path.join(here, "..")):
    sys.path.insert(0, _p)
import jconfig                                                        # noqa: E402
import radio_inputs                                                   # noqa: E402
from joint_rules import radio                                            # noqa: E402
from snapshot import Pending                                          # noqa: E402

N, SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 200000, int(sys.argv[2]) if len(sys.argv) > 2 else 1
XAPP = os.path.join(here, "../../../Controller/xapp/e2e_ctrl")


def walk(rng):
    """Yields None (new UE) or (line for the C code, t, serving, metrics, pending, failed (target, time) or None)."""
    t = 1000.0
    while True:
        yield None
        serving, on, srv, nb, snr, seq, nb_t = 1, 0, -50, -55, 25.0, 0, None
        bad = False
        for _ in range(rng.randint(20, 400)):
            t += 1.0
            on += 1
            if rng.random() < 0.04:                  # change of the serving DU
                serving, on, srv, nb = 3 - serving, 1, nb, srv
            srv += rng.choice((-2, -1, 0, 0, 1, 2))
            nb += rng.choice((-2, -1, 0, 0, 1, 2))
            srv, nb = max(-70, min(-40, srv)), max(-70, min(-40, nb))
            if rng.random() < 0.05:
                bad = not bad
            snr = round(rng.uniform(6, 11) if bad else rng.uniform(9, 30), 1)
            if rng.random() < 0.9:                   # new report
                seq, nb_t = seq + 1, t - round(rng.uniform(0, 0.999), 3)
            known = nb_t is not None
            has_nb = known and rng.random() < 0.95
            has_ul = rng.random() < 0.95
            pend = rng.random() < 0.05
            fail = (rng.choice((1, 2)), t - 0.5) if rng.random() < 0.02 else None
            age = round(t - nb_t, 6) if known else None   # as the integer µs of the C code
            m = {"s_on_du": on, "srv_rsrp": srv if known else None, "nb_du": f"du{3 - serving}" if has_nb else None,
                 "nb_rsrp": nb if has_nb else None, "nb_age_s": age, "nb_seq": seq, "ul_snr": snr if has_ul else None,
                 "ul_mcs": float(round(snr)) if has_ul else None}
            x = [f"{t:.6f}", serving - 1, on, srv if known else "x", 2 - serving if has_nb else "x", nb if has_nb else "x",
                 "x", f"{nb_t:.6f}" if known else "x", snr if has_ul else "x", m["ul_mcs"] if has_ul else "x", int(pend),
                 fail[0] - 1 if fail else "x", f"{fail[1]:.6f}" if fail else "0"]
            yield " ".join(map(str, x)), t, f"du{serving}", m, pend, fail


def main():
    cfg, rng, steps, n = jconfig.load_radio(lambda _: None), random.Random(SEED), [], 0
    for s in walk(rng):
        steps.append(s)
        n += s is not None
        if n >= N:
            break
    with tempfile.TemporaryDirectory() as d:
        exe = os.path.join(d, "ref")
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-DE2AP_V2", f"-I{XAPP}", os.path.join(here, "radio_ref.c"),
                        *(os.path.join(XAPP, "decide", f) for f in ("policy.c", "stability.c", "decide_cfg.c")), "-lm",
                        "-o", exe], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("E2E_")}
        ref = subprocess.run([exe], input="\n".join("R" if s is None else s[0] for s in steps) + "\n", text=True,
                             capture_output=True, check=True, env=env).stdout.splitlines()
    kinds, bad, i = collections.Counter(), 0, 0
    mem = stab = None
    for s in steps:
        if s is None:
            mem, stab = radio.RadioMem(), radio.RadioStab()
            continue
        line, t, serving, m, pend, fail = s
        if fail:
            stab.note_outcome(True, f"du{fail[0]}", fail[1], cfg)
        p = Pending("MOVE", t, "wait") if pend else None
        snap = radio_inputs.snapshot(t, {"ue1": m}, {"ue1": serving}, {"ue1": p})
        d = radio.run(snap, {"ue1": mem}, {"ue1": stab}, cfg)[0]
        got = "|".join((d["action"], d["target"][2:] or "0", d["cause"], d["rule"], d["reason"], d["blocked_by"]))
        kinds[d["action"], d["rule"], d["blocked_by"]] += 1
        if got != ref[i]:
            bad += 1
            if bad <= 5:
                print(f"DIFFERENT at {line}\n  C:      {ref[i]}\n  Python: {got}")
        i += 1
    for k, v in sorted(kinds.items()):
        print(f"{v:8d}  {' '.join(x for x in k if x)}")
    print(f"{i} windows, {bad} different" + ("" if i == len(ref) else f"; C gave {len(ref)} lines"))
    return int(bad > 0 or i != len(ref))


if __name__ == "__main__":
    sys.exit(main())
