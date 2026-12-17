#!/usr/bin/env python3
"""Evaluation of one run of the joint runner (Joint/exp/joint-run.sh). Offline: reads only the run folder.

  joint_eval.py checks  <run>                   prints the checks J1 to J5 ("Jn PASS|FAIL <detail>") and the marks J6
                                                and J7 ("Jn PASS|NOTE <detail>"): a NOTE does not make the run invalid
  joint_eval.py results <run> <summary.csv> <valid yes|no> <reason>
                                                writes kpi.txt, moves.csv, labels.csv; adds one line to the summary

A lost connection of a UE is a result, not an error of the run: in the modes without handover it is expected
(pilot P4, 13 Dec). Only faults of the lab or of a log make a run invalid.
KPIs (note section 5; the limits are start values):
  ue2_ul_in10, ue2_dl_in10   % of the UE2 packets with a one-way delay <= 10 ms; a lost packet is a miss
  ue2_outage_ms   longest row of UE2 packets that are lost or later than 100 ms (as Core/exp/lib/measure.sh m_outage)
  ue1_mbps        upload of UE1 that arrives at the DN
  ue1_loss_pct    UE1 loss from the UE to the DN, against the planned rate (radio and core together)
  ue1_core_loss_pct   UE1 loss between the PSA and the DN only (the KPI of phase 5)
  both_ok_pct     % of the seconds in which UE2 has >= 50 % of its packets within 10 ms in UL and in DL, and UE1
                  loses < 5 % from the UE to the DN. Stricter than both_ok_pct of phase 5 (UL and core loss only).
Files and columns: Joint/exp/DATA.md."""
import csv
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pilots"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import p4_eval    # noqa: E402
import timeline   # noqa: E402

DEADLINE_MS, UE2_MIN_PCT, UE1_MAX_LOSS_PCT, OUTAGE_MS, COMPLETE = 10.0, 50.0, 5.0, 100.0, 0.95
PKT_BITS = 1200 * 8                       # iperf3 -l 1200 (tools/traffic.sh); its rate counts the payload
RAN_ON = ("ran", "both", "joint", "joint-new", "joint-ml", "joint-new-a2", "joint-ml-a2")
CORE_ON = ("core", "both", "joint", "joint-new", "joint-ml", "joint-new-a2", "joint-ml-a2")
UE_OF = {"rob": "UE2", "cam": "UE1"}
SUMMARY = ["time", "scenario", "mode", "run", "valid", "why", "rt_min", "ue2_ul_in10", "ue2_dl_in10", "ue2_outage_ms",
           "ue1_mbps", "ue1_loss_pct", "ue1_core_loss_pct", "both_ok_pct", "ue1_handovers", "ue2_handovers",
           "ue1_exit_moves", "ue2_exit_moves", "ue1_link_lost", "ue2_link_lost", "ue1_end", "ue2_end",
           "session_kept", "dir"]


def text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def table(path):
    """Rows of a CSV file as dicts; "#" lines left out; [] without a file."""
    return list(csv.DictReader(ln for ln in text(path).splitlines() if not ln.startswith("#")))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Run:
    def __init__(self, path):
        self.dir = path.rstrip("/")
        self.set = dict(ln.split("=", 1) for ln in text(self.f("settings.txt")).splitlines() if "=" in ln)
        self.t0, self.tend = num(self.set.get("t0")), num(self.set.get("tend"))
        self.mode = self.set.get("mode", "")
        self.events = table(self.f("events.csv"))
        self.ue_log = {u: text(self.f(f"ue{u}.log")) for u in (1, 2)}
        rows = [ln.split() for ln in text(self.f("counters.csv")).splitlines()]
        self.cnt = [dict(zip(rows[0], map(num, r))) for r in rows[1:] if len(r) == len(rows[0])] if rows else []
        self.ran = table(self.f("ran.csv"))
        try:
            self.trips = json.loads(text(self.f("robot-irtt.json")))["round_trips"]
        except (ValueError, KeyError):
            self.trips = []

    def f(self, name):
        return os.path.join(self.dir, name)

    def inside(self, t):
        return t is not None and self.t0 <= t <= self.tend

    def ue_times(self, u, what):
        """Times (epoch s) of the lines with <what> in the UE log, in the timeline."""
        out = [p4_eval.events(ln, what, 0) for ln in self.ue_log[u].splitlines() if what in ln]
        return [t[0] for t in out if t and self.inside(t[0])]

    def lost(self, u):
        """Times at which the UE lost its link. Normal case: the UE starts an RRC re-establishment. Without one, but with
        no link at the end (end_ue<u>=none), only the network saw the loss: the DU removed the UE after its UL failure
        timer (OAI nr_mac_check_ul_failure), and the UE log has no line. Then: the last second with UL data in ran.csv.
        UL data also in the last 2 s of the run: the link was there, and end_ue<u>=none is a read error. The runner reads
        nrMAC_stats.log once, and the DU writes this file anew each time (run psa-b-worse-joint-new-20261214-145950)."""
        t = self.ue_times(u, "Initiating RRC re-establishment")
        if not t and self.set.get(f"end_ue{u}") == "none":
            t = [num(r["t_unix"]) for r in self.ran if r["cu_ue_id"] == str(u) and (num(r["ul_mbps"]) or 0) > 0
                 and self.inside(num(r["t_unix"]))][-1:]
            if t and t[0] >= self.tend - 2:
                return []
        return t


# --- moves -------------------------------------------------------------------------------------------------
def ran_moves(run):
    """Handovers of the xApp from its [act] lines (Controller/xapp/e2e_ctrl/act/act.c). The log has the time since
    the xApp start; ran.csv has both times."""
    base = next((num(r["t_unix"]) - num(r["t_rel_s"]) for r in run.ran if num(r.get("t_rel_s")) is not None), None)
    cause = {(r["cu_ue_id"], r["target_du"], num(r["t_unix"])): r["cause"]
             for r in table(run.f("ran_decide.csv")) if r.get("sent") == "1"}
    out = []
    for ln in text(run.f("xapp.log")).splitlines():
        m = re.search(r"\[act\] t=(\d+) handover CU UE ID (\d+)(?: DU\d)? -> DU(\d)(.*)", ln)
        if not m or base is None:
            continue
        t, ue, du, rest = base + int(m[1]), m[2], m[3], m[4]
        if rest.endswith("CONTROL sent"):
            why = next((c for (u, d, tc), c in cause.items() if u == ue and d == du and abs(tc - t) <= 2), "")
            out.append({"t": t, "ue": f"UE{ue}", "kind": "cell", "target": f"DU{du}", "rule": why,
                        "result": "not confirmed", "confirm_s": ""})
        c = re.search(r"-> DU\d confirmed after ([0-9.]+) s", ln)
        if c:
            for x in reversed(out):
                if x["ue"] == f"UE{ue}" and x["target"] == f"DU{du}":
                    x["result"], x["confirm_s"] = "confirmed", c[1]
                    break
    return out


def core_moves(run):
    """Exit changes of the core controller (decisions.csv: action MOVE or RETURN, confirmation in the reason text)."""
    out, last = [], {}
    for r in table(run.f("decisions.csv")):
        f = r["flow"]
        if r["action"] in ("MOVE", "RETURN"):
            last[f] = {"t": num(r["t"]), "ue": UE_OF[f], "kind": "exit", "target": f"PSA-{r['target'].upper()}",
                       "rule": r["rule"], "result": "refused" if r["result"] == "fail" else "not confirmed", "confirm_s": ""}
            out.append(last[f])
        m = re.match(r"(?:MOVE|RETURN) confirmed after ([0-9.]+) s", r["reason"])
        if m and f in last:
            last[f]["result"], last[f]["confirm_s"] = "confirmed", m[1]
    return out


def all_moves(run):
    """Moves in the timeline in time order, with the last event before each move."""
    ev = [(num(e["t_real"]), f"{e['type']} {e['target']} {e['value']}".replace("  ", " ")) for e in run.events]
    out = sorted((m for m in ran_moves(run) + core_moves(run) if run.inside(m["t"])), key=lambda m: m["t"])
    for m in out:
        before = [e for e in ev if e[0] is not None and e[0] <= m["t"]]
        m["s"] = m["t"] - run.t0
        m["last_event"], m["s_after_event"] = (before[-1][1], f"{m['t'] - before[-1][0]:.1f}") if before else ("", "")
    return out


# --- true cause ----------------------------------------------------------------------------------------------
def labels(run):
    """One row for each value of each event type with its real start and end: the true cause (ML label). It must
    never be an input of a controller or of a model (note section 6.1 item 6). normal = the value at the start."""
    start = {("noise", "du1"): "-75", ("noise", "du2"): "-75", ("n9", "a"): "0", ("fault", "a"): "off",
             ("fault", "b"): "off", ("rate", "a"): "off", ("rate", "b"): run.set.get("RATE_B_MBIT", "off"),
             ("cam-load", "ue1"): "off"}
    start.update({("loss", f"ue{u}-du{d}"): "0" for u in (1, 2) for d in (1, 2)})
    if any((e["type"], e["target"]) == ("n9", "b") for e in run.events):     # only in timelines that use it
        start["n9", "b"] = "0"
    for c in run.set.get("HUB_INIT", "").split(";"):
        w = c.split()
        if len(w) == 4:
            start["loss", f"{w[1]}-{w[2]}"] = w[3]
    side = {"loss": "ran", "noise": "ran"}
    rows, cur = [], {k: (v, run.t0) for k, v in start.items()}

    def close(k, t):
        v, t1 = cur[k]
        if t > t1:
            rows.append([side.get(k[0], "core"), k[0], k[1], v, "yes" if v == start.get(k) else "no",
                         f"{t1:.3f}", f"{t:.3f}", f"{t1 - run.t0:.1f}", f"{t - run.t0:.1f}"])
    for e in run.events:
        k, t = (e["type"], e["target"]), num(e["t_real"])
        if e["result"] != "ok" or t is None:
            continue
        cur.setdefault(k, (start.get(k, ""), run.t0))
        close(k, t)
        cur[k] = (e["value"], t)
    for k in cur:
        close(k, run.tend)
    return sorted(rows, key=lambda r: (float(r[5]), r[1], r[2]))


# --- KPIs ----------------------------------------------------------------------------------------------------
def planned_packets(run, a, b):
    """Packets that UE1 should send from a to b: the base rate, plus the second upload while it is on."""
    n = float(run.set["CAM_RATE_MBIT"]) * (b - a)
    ev = [(num(e["t_real"]), e["value"]) for e in run.events if e["type"] == "cam-load" and e["result"] == "ok"]
    for i, (t, v) in enumerate(ev):
        t2 = ev[i + 1][0] if i + 1 < len(ev) else run.tend
        if v != "off":
            n += float(v) * max(0.0, min(b, t2) - max(a, t))
    return n * 1e6 / PKT_BITS


def diff(a, b, cols):
    v = [None if a.get(c) is None or b.get(c) is None else b[c] - a[c] for c in cols]
    return None if None in v else sum(v)


def kpis(run):
    out = {}
    sent = [(r["timestamps"]["client"]["send"]["wall"] / 1e9, r.get("delay", {}), r["lost"]) for r in run.trips]
    sent = [(t, d.get("send", 1e12) / 1e6, d.get("receive", 1e12) / 1e6, lost) for t, d, lost in sent if run.inside(t)]
    if sent:
        out["ue2_ul_in10"] = 100 * sum(u <= DEADLINE_MS for _, u, _, _ in sent) / len(sent)
        out["ue2_dl_in10"] = 100 * sum(d <= DEADLINE_MS for _, _, d, _ in sent) / len(sent)
        best = cur = 0
        for _, u, d, lost in sent:
            cur = cur + 1 if lost != "false" or max(u, d) > OUTAGE_MS else 0
            best = max(best, cur)
        out["ue2_outage_ms"] = best * 10
    dn, psa = ("cam_ul_a", "cam_ul_b"), ("cam_psa_a", "cam_psa_b")
    rows = [r for r in run.cnt if r["t"] is not None and run.t0 <= r["t"] <= run.tend]
    # UE1 starts some 100 ms after t0 (iperf3): count from the first full second with its packets
    first = next((i + 1 for i, (a, b) in enumerate(zip(rows, rows[1:])) if (diff(a, b, dn) or 0) > 0), None)
    if first is not None and len(rows) > first + 1:
        a, b = rows[first], rows[-1]
        got, core, plan = diff(a, b, dn), diff(a, b, psa), planned_packets(run, a["t"], b["t"])
        if got is not None:
            out["ue1_mbps"] = got * PKT_BITS / (b["t"] - a["t"]) / 1e6
            out["ue1_loss_pct"] = max(0.0, 100 * (1 - got / plan))
            if core:
                out["ue1_core_loss_pct"] = max(0.0, 100 * (1 - got / core))
        ok = n = j = 0
        for x, y in zip(rows[first:], rows[first + 1:]):
            while j < len(sent) and sent[j][0] < x["t"]:
                j += 1
            k = j
            while k < len(sent) and sent[k][0] < y["t"]:
                k += 1
            sel, got = sent[j:k], diff(x, y, dn)
            if not sel or got is None:
                continue
            n += 1
            ok += (100 * sum(s[1] <= DEADLINE_MS for s in sel) / len(sel) >= UE2_MIN_PCT
                   and 100 * sum(s[2] <= DEADLINE_MS for s in sel) / len(sel) >= UE2_MIN_PCT
                   and 100 * (1 - got / planned_packets(run, x["t"], y["t"])) < UE1_MAX_LOSS_PCT)
        if n:
            out["both_ok_pct"] = 100 * ok / n
    return out


# --- checks --------------------------------------------------------------------------------------------------
def cu_faults(run):
    """Handovers that the CU never completed because it dropped late messages of the UE (runs of 13 and 14 Dec).
    The CU changes to the new DU, then drops what still comes from the old DU (OAI f1ap_cu_rrc_message_transfer.c,
    "unexpected DU UE ID"). In these runs it then never got the "handover complete", it kept the UE on the old DU for
    36 s, and it got no measurement report of this UE any more. [(UE number, handover number of this UE)]"""
    out, n, wait = [], {}, {}            # wait: UE -> True if the CU dropped a message since its handover started
    for ln in text(run.f("cu.out")).splitlines():
        if m := re.search(r"HO acknowledged: Send reconfiguration for UE (\d+)/", ln):
            n[m[1]] = n.get(m[1], 0) + 1
            wait[m[1]] = False
        elif m := re.search(r"UE (\d+) Handover: trigger release", ln):
            wait.pop(m[1], None)
        elif "unexpected DU UE ID" in ln:   # the line does not name the UE
            wait = {u: True for u in wait}
        elif (m := re.search(r"UE (\d+): release request from source cell .* marking HO as complete", ln)) and wait.pop(m[1], False):
            out.append((int(m[1]), n[m[1]]))
    return out + [(int(u), n[u]) for u, dropped in wait.items() if dropped]   # not released before the end of the log


def lost_commands(run):
    """Handover commands that the CU sent but the UE never processed (pilot P5 of 14 Dec, handover 34: the UE stayed on the old
    DU, which stops serving it 21 ms after the stop order of the CU, so the UE lost its link). Both logs have the RNTI that the
    UE had before the handover: OAI rrc_gNB_mobility.c "HO acknowledged" and rrc_UE.c "Processing reconfigurationWithSync".
    [(UE number, handover number of this UE)]"""
    out, n, cu = [], {1: 0, 2: 0}, text(run.f("cu.out"))
    got = {u: {int(x, 16) for x in re.findall(r"RNTI 0x([0-9a-f]+) Processing reconfigurationWithSync", run.ue_log[u])} for u in n}
    for u, rnti in re.findall(r"HO acknowledged: Send reconfiguration for UE ([12])/RNTI ([0-9a-f]+)", cu):
        u = int(u)
        n[u] += 1
        if run.ue_log[u] and int(rnti, 16) not in got[u]:
            out.append((u, n[u]))
    return out


def ho_list(found):
    return ", ".join(f"UE{u} handover {k}" for u, k in found)


def marks(run):
    """[(name, handovers, text for the summary, text for valid.txt)]: marks of a run, not checks."""
    return [("J6", ho_list(cu_faults(run)), "CU fault", "handovers that the CU never completed (late message dropped)"),
            ("J7", ho_list(lost_commands(run)), "command lost", "handover commands that never reached the UE")]


def checks(run):
    """[(name, passed, detail)]"""
    res, secs = [], run.tend - run.t0
    res.append(("J1", run.set.get("xapp_alive") == "yes", f"xApp ran to the end: {run.set.get('xapp_alive', 'no')}"))
    single, count = p4_eval.fallbacks(text(run.f("cu.out")))
    ho = {u: len(run.ue_times(u, "Processing reconfigurationWithSync")) for u in (1, 2)}
    cmd = {u: sum(m["ue"] == f"UE{u}" for m in ran_moves(run)) for u in (1, 2)}
    ok = not single and count == 0 and all(ho[u] <= cmd[u] for u in ho)
    if run.mode not in RAN_ON:
        ok = ok and not any(cmd.values())
    res.append(("J2", ok, f"handovers in the UE logs: UE1 {ho[1]} UE2 {ho[2]}, commands of the xApp: UE1 {cmd[1]} UE2 "
                          f"{cmd[2]}{'' if run.mode in RAN_ON else ' (mode without RAN decisions: want 0)'}, "
                          f"by the CU itself: {max(len(single), count)} (want 0)"))
    posts = sum(" POST " in ln for ln in text(run.f("ctrl-ti.log")).splitlines())
    res.append(("J3", run.mode in CORE_ON or posts == 0,
                f"exit change requests: {posts}{'' if run.mode in CORE_ON else ' (mode without core decisions: want 0)'}"))
    part = {}
    for u in (1, 2):   # a UE without a link has no radio values: count until it loses its link
        until = min(run.lost(u) + [run.tend]) - run.t0
        t = {int(num(r["t_unix"]) - run.t0) for r in run.ran if r["cu_ue_id"] == str(u) and 0 <= num(r["t_unix"]) - run.t0 < until}
        part[f"radio UE{u}"] = len(t) / max(1.0, until)
    c = [r for r in run.cnt if run.inside(r["t"]) and r.get("rob_psa_a") is not None and r.get("rob_psa_b") is not None]
    part["counters"] = len(c) / secs
    for name, keys in (("echo", ("exit",)), ("queue", ("exit", "dir"))):
        rows = [r for r in table(run.f(f"{name}.csv")) if run.inside(num(r["t"]))]
        want = ("a", "b") if name == "echo" else ("a-ul", "a-dl", "b-ul", "b-dl")
        for w in want:
            part[f"{name} {w}"] = sum("-".join(r[k] for k in keys) == w for r in rows) / secs
    bad = {k: v for k, v in part.items() if v < COMPLETE}
    res.append(("J4", not bad, "logs with a row in >= 95 % of the seconds: " +
                ("all" if not bad else "missing in " + ", ".join(f"{k} {100 * v:.0f} %" for k, v in bad.items()))))
    cam = bool(re.search(r"received [0-9.]+ Mbit/s", text(run.f("camera.txt"))))
    gone = bool(run.lost(1)) or run.set.get("end_ue1") == "none"
    failed = [f"{e['type']} at {e['t_plan']} s" for e in run.events if e["result"] != "ok"]
    res.append(("J5", bool(run.trips) and (cam or gone) and not failed,
                f"traffic results: UE2 {'yes' if run.trips else 'no'}, UE1 {'yes' if cam else 'no'}"
                f"{' (UE1 lost its link)' if gone else ''}; failed events: {', '.join(failed) or 'none'}"))
    return res


def results(run, summary, valid, why):
    row = {k: "-" for k in SUMMARY}
    row.update(time=time.strftime("%Y-%m-%dT%H:%M:%S"), scenario=run.set.get("scenario", "-"), mode=run.mode or "-",
               run=run.set.get("run", "-"), valid=valid, why=why, dir=os.path.basename(run.dir))
    notes = [f"{name} NOTE {short}: {hos}".replace(",", ";") for name, hos, short, _ in marks(run) if hos]
    row["why"] = ";".join(x for x in [why, *notes] if x)   # a mark does not change the column "valid"
    m = re.search(r"^V6 \w+ hub rt min ([0-9.]+)", text(run.f("valid.txt")), re.M)
    row["rt_min"] = m[1] if m else "-"
    if run.t0 and run.tend:
        mv = all_moves(run)
        for k, v in kpis(run).items():
            row[k] = f"{v:.0f}" if k == "ue2_outage_ms" else f"{v:.2f}" if k.startswith("ue1_") else f"{v:.1f}"
        for u in (1, 2):
            row[f"ue{u}_handovers"] = sum(x["ue"] == f"UE{u}" and x["kind"] == "cell" for x in mv)
            row[f"ue{u}_exit_moves"] = sum(x["ue"] == f"UE{u}" and x["kind"] == "exit" for x in mv)
            row[f"ue{u}_link_lost"] = len(run.lost(u))
            row[f"ue{u}_end"] = run.set.get(f"end_ue{u}", "-")
        row["session_kept"] = run.set.get("session_kept", "-")
        with open(run.f("moves.csv"), "w", newline="") as f:
            cols = ["t", "s", "ue", "kind", "target", "rule", "result", "confirm_s", "last_event", "s_after_event"]
            w = csv.DictWriter(f, cols)
            w.writeheader()
            w.writerows({**x, "t": f"{x['t']:.3f}", "s": f"{x['s']:.1f}"} for x in mv)
        with open(run.f("labels.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["side", "type", "target", "value", "normal", "t_start", "t_end", "s_start", "s_end"])
            w.writerows(labels(run))
        for x in mv:
            print(f"   {x['s']:6.1f} s  {x['ue']} -> {x['target']} ({x['rule'] or 'command'}), {x['result']}"
                  + (f", {x['s_after_event']} s after '{x['last_event']}'" if x["last_event"] else ""))
        for u in (1, 2):
            for t in run.lost(u):
                print(f"   {t - run.t0:6.1f} s  UE{u} lost its link")
    with open(run.f("kpi.txt"), "w") as f:
        f.writelines(f"{k}={row[k]}\n" for k in SUMMARY)
    new = not os.path.exists(summary)
    with open(summary, "a", newline="") as f:
        w = csv.DictWriter(f, SUMMARY)
        if new:
            w.writeheader()
        w.writerow(row)
    shown = f" ({row['why']})" if row["why"] else ""
    print(f"   valid {valid}{shown} | rt {row['rt_min']} | UE2 within 10 ms UL {row['ue2_ul_in10']} % "
          f"DL {row['ue2_dl_in10']} %, longest outage {row['ue2_outage_ms']} ms | UE1 {row['ue1_mbps']} Mbit/s, loss "
          f"{row['ue1_loss_pct']} % | both good {row['both_ok_pct']} % | session kept {row['session_kept']}")


def main():
    run = Run(sys.argv[2])
    if sys.argv[1] == "checks":
        for name, ok, detail in checks(run):
            print(name, "PASS" if ok else "FAIL", detail)
        for name, hos, _, what in marks(run):
            print(name, "NOTE" if hos else "PASS", f"{what}: {hos or 'none'}")
    else:
        results(run, *sys.argv[3:6])
    return 0


if __name__ == "__main__":
    sys.exit(main())
