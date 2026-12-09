"""Decision log of the core controller (phase 5, Stage 5): one CSV row per flow and window.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.4 ("Each decision is one line in a decision log
(CSV). The values come from environment variables and are written in the header of the decision log").
Header: lines "# <name>=<value>" with the configuration, then the column names.
Equivalent of Controller/xapp/e2e_ctrl/decide/decision_log.c (RAN controller). row_values() takes the values of one
row from the snapshot, the decision, the rule memory and the NEF subscription of the flow.
"""
import csv

COLUMNS = ["t", "flow", "exit_seen", "pkts_a", "pkts_b", "ti_sub",
           "rob_n", "rob_lost", "rob_ul_p50", "rob_ul_p90", "rob_ul_in", "rob_dl_p50", "rob_dl_p90", "rob_dl_in",
           "prb_n", "prb_lost", "prb_ul_p90", "prb_dl_p90", "prb_ul_in", "prb_dl_in", "prb_win_n", "prb_win_in",
           "rob_dl_min", "rob_ul_min_w", "prb_win_ul_min", "prb_win_dl_min",
           "ref_rob_ul", "ref_rob_dl", "ref_prb_ul", "ref_prb_dl",
           "c1_streak", "c3_streak",
           "rule", "action", "target", "result", "reason"]


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:.2f}"
    return str(v)


class DecisionLog:
    def __init__(self, path, cfg):
        self.f = open(path, "w", newline="", encoding="ascii")
        for k in sorted(cfg):
            self.f.write(f"# {k}={cfg[k]}\n")
        self.w = csv.writer(self.f)
        self.w.writerow(COLUMNS)
        self.f.flush()

    def row(self, values):
        self.w.writerow([_fmt(values.get(c)) for c in COLUMNS])
        self.f.flush()

    def close(self):
        self.f.close()


def exit_seen(a, b):
    """Exit of a flow in this window from its packet counts: a, b, ab (both), - (no packets), "" (unknown)."""
    if a is None or b is None:
        return ""
    if a > 0 and b > 0:
        return "ab"
    return "a" if a > 0 else ("b" if b > 0 else "-")


def row_values(snap, d, mem, ti_sub, result):
    """One row: snap = Snapshot, d = decision of the flow, mem = RuleMem of the flow, ti_sub = its subscription ID."""
    f = d["flow"]
    e, r, p = snap.entities[f], snap.entities["rob"].metrics, snap.points["a"].metrics
    a, b = e.metrics["pkts_a"], e.metrics["pkts_b"]
    ref = snap.ref or {}
    return {"t": f"{snap.t:.3f}", "flow": f, "exit_seen": exit_seen(a, b), "pkts_a": a, "pkts_b": b,
            "ti_sub": ti_sub,
            "rob_n": r["n"], "rob_lost": r["lost"], "rob_ul_p50": r["ul_p50"], "rob_ul_p90": r["ul_p90"],
            "rob_ul_in": r["ul_in"], "rob_dl_p50": r["dl_p50"], "rob_dl_p90": r["dl_p90"], "rob_dl_in": r["dl_in"],
            "prb_n": p["n"], "prb_lost": p["lost"], "prb_ul_p90": p["ul_p90"], "prb_dl_p90": p["dl_p90"],
            "prb_ul_in": p["ul_in"], "prb_dl_in": p["dl_in"],
            "prb_win_n": p["win_n"], "prb_win_in": None if p["win_ul_in"] is None else min(p["win_ul_in"], p["win_dl_in"]),
            "rob_dl_min": r["dl_min"], "rob_ul_min_w": r["ul_min_w"],
            "prb_win_ul_min": p["win_ul_min"], "prb_win_dl_min": p["win_dl_min"],
            "ref_rob_ul": ref.get("rob_ul"), "ref_rob_dl": ref.get("rob_dl"),
            "ref_prb_ul": ref.get("prb_ul"), "ref_prb_dl": ref.get("prb_dl"),
            "c1_streak": mem.c1_streak, "c3_streak": mem.c3_streak,
            "rule": d["rule"], "action": d["action"], "target": d["target"], "result": result,
            "reason": d["reason"]}
