"""True cause of each UE and second: the answer for target B. Python 3 standard library only.

Source: labels.csv (the injected events, made from events.csv by Joint/exp/joint_eval.py). The serving DU and the serving
PSA of the UE at that second decide if an event concerns the UE:

  radio  the path loss of the link UE - serving DU is higher than at the start of the run, or
         the UL noise of the serving DU is higher than at the start (-75 dBFS)
  core   the serving PSA has an N9 delay or a cut, or a fault, or
         a rate limit that is lower than the planned rate of UE1 on this PSA (base rate plus the extra upload)

Classes: none, radio, core, both. Limit (phase 7 note, section 8 item 4): this is the injected cause. It does not show
if the event had an effect. A small step of the path loss is "radio" also when the link is still good.
Never an input of a model.
"""
from dataset.run import num

CLASSES = ("none", "radio", "core", "both")


def _active(run, t):
    """(type, target) -> value of the label row that is active at time t."""
    out = {}
    for r in run.labels:
        a, b = num(r["t_start"]), num(r["t_end"])
        if a is not None and b is not None and a <= t < b:
            out[(r["type"], r["target"])] = r["value"]
    return out


def _start(run):
    """(type, target) -> value at the start of the run (normal = yes rows with s_start 0)."""
    out = {}
    for r in run.labels:
        if r["normal"] == "yes" and num(r["s_start"]) == 0.0:
            out[(r["type"], r["target"])] = r["value"]
    return out


def ue1_planned_mbit(run, act):
    base = num(run.set.get("CAM_RATE_MBIT")) or 0.0
    extra = num(act.get(("cam-load", "ue1")))
    return base + (extra or 0.0)


def cause(run, t, ue, du, psa, ue1_psa, start=None):
    """Class of UE ue (1 or 2) at time t. du: serving DU (1, 2 or None), psa and ue1_psa: 'a', 'b' or None."""
    act, start = _active(run, t), start if start is not None else _start(run)
    radio = core = False
    if du is not None:
        key = ("loss", f"ue{ue}-du{du}")
        now, s = num(act.get(key)), num(start.get(key))
        radio |= now is not None and s is not None and now > s
        key = ("noise", f"du{du}")
        now, s = num(act.get(key)), num(start.get(key, "-75"))
        radio |= now is not None and s is not None and now > s
    if psa is not None:
        n9 = act.get(("n9", psa))
        core |= n9 is not None and n9 not in ("0", "")
        core |= act.get(("fault", psa)) == "on"
        lim = num(act.get(("rate", psa)))
        core |= lim is not None and ue1_psa == psa and ue1_planned_mbit(run, act) > lim
    return CLASSES[radio + 2 * core]


def start_values(run):
    return _start(run)
