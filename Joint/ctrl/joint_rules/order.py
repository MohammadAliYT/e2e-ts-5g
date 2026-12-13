"""Order of the handovers and the PSA changes (phase 6, notes/phase6-joint-controller.md section 3.1). Pure module: the
decisions of the radio rules (radio.run) and of the core rules (decide.run) of one window in, the same decisions out,
with at most one move.

  1. A running move (PSA change or handover, of any UE): every new move waits for its result. One exception: the way back
     after a PSA change that was not confirmed is part of that move.
  2. UE2 before UE1 (rank, config.py); for each UE the handover before the PSA change: a radio problem of the UE is also
     seen as delay, and without a radio link no PSA helps. (If UE1 fills the PSA of UE2, decide.run already lets UE1
     move first and holds UE2.)
  3. C1 (delay) of a UE waits while its radio rule counts ("counting", at most one more window): the radio may be the
     cause. If the radio is bad but no handover is possible (no better cell, hold, block), the PSA change is free.
"""
FLOW_UE = {"rob": "ue2", "cam": "ue1"}


def run(core, ran, core_pending, ho_pending, rank, held):
    """core: decisions of decide.run; ran: decisions of radio.run; core_pending: flow -> Pending or None; ho_pending: set
    of UEs with a running handover; rank: flows in the order of their priority; held: function (decision, why) -> the same
    core decision as STAY. Returns (core, ran)."""
    core, ran = {d["flow"]: d for d in core}, {d["ue"]: dict(d) for d in ran}
    order = list(core)

    def hold_core(f, why):
        if core[f]["action"] != "STAY":
            core[f] = held(core[f], why)

    def hold_ran(u, why):
        if ran[u]["action"] == "MOVE" and not ran[u]["blocked_by"]:
            ran[u]["blocked_by"] = why

    psa_busy = [f for f, p in core_pending.items() if p is not None and p.status != "confirmed"]
    if ho_pending:
        for f in core:
            hold_core(f, f"handover of {'/'.join(sorted(ho_pending)).upper()} running (one move at a time)")
    if psa_busy or ho_pending:
        why = f"PSA change of {FLOW_UE[psa_busy[0]].upper()} running" if psa_busy else "handover running"
        for u in ran:
            hold_ran(u, why)
    else:
        first = None
        for f in rank:
            u = FLOW_UE[f]
            r = ran.get(u)
            if r is not None and r["action"] == "MOVE" and not r["blocked_by"]:
                if first:
                    hold_ran(u, f"{first} first (one move per window)")
                else:
                    first = f"handover of {u.upper()}"
            if core[f]["action"] != "STAY":
                if first:
                    hold_core(f, f"{first} first")
                elif core[f]["rule"] == "C1" and r is not None and r.get("counting"):
                    hold_core(f, f"radio check of {u.upper()} first ({r['reason']})")
                else:
                    first = f"PSA change of {u.upper()}"
    return [core[f] for f in order], list(ran.values())
