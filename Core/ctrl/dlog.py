"""Decision log of the core controller (phase 5, Stage 5): one CSV row per flow and window.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.4 ("Each decision is one line in a decision log
(CSV). The values come from environment variables and are written in the header of the decision log").
Header: lines "# <name>=<value>" with the configuration, then the column names.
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
