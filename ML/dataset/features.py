"""Inputs of the model: one feature row per UE and second. Python 3 standard library only, so the same code can later
run inside a controller (phase 7 note, section 7.1).

Rule: the row of second T uses only values with a time <= T, and only values that a controller can see at T:
  radio  ran.csv (window (T-1, T]) and ran_state.csv of the xApp
  core   echo.csv, queue.csv (serving and other PSA), counters.csv
  UE2    its packets (the controller reads robot-live.txt), the probe through PSA-A (probe-live.txt)
Never an input: events.csv, labels.csv, the planned rate of UE1, the time since the start of the run, the run name, the
mode. Missing value = None (LightGBM handles it).

Not yet: the 10 ms values of mac_raw.csv and rlc_raw.csv (RAW_LOG=1). The runs before 15 Dec do not have them.
"""
import bisect
import math

from dataset.run import num

PKT_BITS = 1200 * 8
DEADLINE_MS = 10.0

RADIO = ["pusch_snr", "pucch_snr", "ul_mcs", "dl_mcs", "ul_bler", "dl_bler", "ul_mbps", "dl_mbps", "ul_retx_pct",
         "dl_retx_pct", "ul_harq_err", "dl_harq_err", "srv_rsrp_dbm", "nb_rsrp_dbm", "srv_age_ms", "nb_age_ms",
         "cell_prb_dl", "cell_prb_ul", "ul_buf_bytes_mean", "ul_buf_bytes_max", "dl_buf_bytes_mean",
         "dl_buf_bytes_max", "dl_hol_us_mean", "dl_hol_us_max", "rlc_delay_dl_us", "phr_db", "dl_prb_n", "ul_prb_n"]
RADIO_TREND = ["pusch_snr", "ul_mcs", "ul_bler", "srv_rsrp_dbm", "nb_gap_db", "ul_mbps", "ul_retx_pct", "cell_prb_ul"]
STATE = ["s_on_du", "ho_count", "srv_n_ue", "alt_prb_ul_med"]
FLOW = {1: "cam", 2: "rob"}


def _pct(v, q):
    if not v:
        return None
    v = sorted(v)
    x = v[min(len(v) - 1, int(q * len(v)))]
    return None if math.isinf(x) else x


def _pkt_stats(pk, times, a, b, pre):
    """Share within the deadline, median and 90 % value of the UL and DL delay of the packets sent in (a, b]."""
    i, j = bisect.bisect_right(times, a), bisect.bisect_right(times, b)
    sel = pk[i:j]
    out = {f"{pre}_n": len(sel)}
    for k, d in ((1, "ul"), (2, "dl")):
        v = [p[k] for p in sel]
        out[f"{pre}_{d}_in10"] = 100 * sum(x <= DEADLINE_MS for x in v) / len(v) if v else None
        out[f"{pre}_{d}_p50"], out[f"{pre}_{d}_p90"] = _pct(v, 0.5), _pct(v, 0.9)
        out[f"{pre}_{d}_lost"] = sum(math.isinf(x) for x in v) if v else None
    return out


class Features:
    """Index of one run (dataset.run.Run) by second."""

    def __init__(self, run):
        self.run = run
        self.ran = {}                                   # (second, ue, du) -> row
        for r in run.ran:
            t, ue, du = num(r["t_unix"]), num(r["cu_ue_id"]), num(r["du"])
            if t is not None and ue is not None and du is not None:
                self.ran[(int(t), int(ue), int(du))] = r
        self.state = {}                                 # (second, ue) -> row
        for r in run.ran_state:
            t, ue = num(r["t_unix"]), num(r["cu_ue_id"])
            if t is not None and ue is not None:
                self.state[(int(t), int(ue))] = r
        self.echo = {}                                  # psa -> ([t], [rtt or None])
        for r in run.echo:
            t = num(r["t"])
            if t is not None:
                ts, vs = self.echo.setdefault(r["exit"], ([], []))
                ts.append(t)
                vs.append(num(r["rtt_ms"]))
        self.queue = {}                                 # (psa, dir) -> ([t], [row])
        for r in run.queue:
            t = num(r["t"])
            if t is not None:
                ts, rs = self.queue.setdefault((r["exit"], r["dir"]), ([], []))
                ts.append(t)
                rs.append(r)
        self.cnt = [r for r in run.cnt if r.get("t") is not None]
        self.cnt_t = [r["t"] for r in self.cnt]
        self.rob_t = [p[0] for p in run.rob]
        self.prb_t = [p[0] for p in run.prb]
        self._psa = {}

    # --- serving DU and PSA (also used for the cause label) --------------------------------------------------------
    def serving_du(self, ue, sec):
        for s in range(sec, sec - 5, -1):               # the last row of the last 5 s
            r = self.state.get((s, ue))
            if r is not None and num(r["du"]) is not None:
                return int(num(r["du"]))
        return None

    def serving_psa(self, ue, sec):
        """PSA ('a' or 'b') with the most UL packets of the UE flow in the last counter interval that ends <= sec. No
        packet: the last known PSA, at the start 'a' (the default path of the ULCL)."""
        f = FLOW[ue]
        k = bisect.bisect_right(self.cnt_t, sec) - 1
        last = "a"
        for i in range(1, k + 1):
            if (f, i) in self._psa:
                last = self._psa[(f, i)]
                continue
            a, b = self.cnt[i - 1], self.cnt[i]
            da = (b.get(f"{f}_psa_a") or 0) - (a.get(f"{f}_psa_a") or 0)
            db = (b.get(f"{f}_psa_b") or 0) - (a.get(f"{f}_psa_b") or 0)
            last = "a" if da > db else "b" if db > da else last
            self._psa[(f, i)] = last
        return last

    # --- feature row -----------------------------------------------------------------------------------------------
    def _radio(self, ue, du, sec):
        r = self.ran.get((sec, ue, du)) if du is not None else None
        out = {k: num(r[k]) if r is not None and k in r else None for k in RADIO}
        nb, srv = out["nb_rsrp_dbm"], out["srv_rsrp_dbm"]
        out["nb_gap_db"] = nb - srv if nb is not None and srv is not None else None
        return out

    def _echo(self, psa, sec, pre):
        ts, vs = self.echo.get(psa, ([], []))
        i, j = bisect.bisect_right(ts, sec - 3), bisect.bisect_right(ts, sec)
        last = vs[j - 1] if j > 0 and ts[j - 1] > sec - 1 else None
        win = vs[i:j]
        ok = [v for v in win if v is not None]
        return {f"{pre}_last": last, f"{pre}_max3": max(ok) if ok else None,
                f"{pre}_lost3": sum(v is None for v in win) if win else None}

    def _queue(self, psa, sec, pre):
        out = {}
        for d in ("ul", "dl"):
            ts, rs = self.queue.get((psa, d), ([], []))
            j = bisect.bisect_right(ts, sec)
            r, r0 = (rs[j - 1] if j > 0 else None), (rs[j - 2] if j > 1 else None)
            drops = num(r["drops"]) if r else None
            drops0 = num(r0["drops"]) if r0 else None
            out[f"{pre}_{d}_drops"] = drops - drops0 if drops is not None and drops0 is not None else None
            out[f"{pre}_{d}_backlog"] = num(r["backlog_bytes"]) if r else None
            out[f"{pre}_{d}_limited"] = (0 if r["qdisc"] == "none" else 1) if r else None
        return out

    def _counters(self, ue, psa, sec):
        f = FLOW[ue]
        k = bisect.bisect_right(self.cnt_t, sec) - 1
        if k < 1:
            return {"flow_psa_pps": None, "flow_dn_pps": None, "flow_loss_behind_psa": None}
        a, b = self.cnt[k - 1], self.cnt[k]
        dt = b["t"] - a["t"]
        into = (b.get(f"{f}_psa_{psa}") or 0) - (a.get(f"{f}_psa_{psa}") or 0)
        dn = sum((b.get(f"{f}_ul_{x}") or 0) - (a.get(f"{f}_ul_{x}") or 0) for x in "ab")
        return {"flow_psa_pps": into / dt if dt > 0 else None, "flow_dn_pps": dn / dt if dt > 0 else None,
                "flow_loss_behind_psa": 100 * (1 - dn / into) if into > 0 else None}

    def row(self, ue, sec):
        du, psa = self.serving_du(ue, sec), self.serving_psa(ue, sec)
        other_ue = 3 - ue
        out = {"ue": ue, "du": du, "psa_b": None if psa is None else int(psa == "b"),
               "same_du": None if du is None else int(self.serving_du(other_ue, sec) == du),
               "same_psa": int(self.serving_psa(other_ue, sec) == psa)}
        now = self._radio(ue, du, sec)
        out.update(now)
        for lag in (1, 3):
            old = self._radio(ue, du, sec - lag)
            for k in RADIO_TREND:
                out[f"{k}_d{lag}"] = now[k] - old[k] if now[k] is not None and old[k] is not None else None
        st = self.state.get((sec, ue))
        for k in STATE:
            out[k] = num(st[k]) if st is not None and k in st else None
        other = "b" if psa == "a" else "a"
        out.update(self._echo(psa, sec, "echo_srv"))
        out.update(self._echo(other, sec, "echo_oth"))
        out.update(self._queue(psa, sec, "q_srv"))
        out.update(self._queue(other, sec, "q_oth"))
        out.update(self._counters(ue, psa, sec))
        out.update(_pkt_stats(self.run.rob, self.rob_t, sec - 1, sec, "rob"))
        r3 = _pkt_stats(self.run.rob, self.rob_t, sec - 3, sec, "rob3")
        out["rob3_ul_in10"], out["rob3_dl_in10"] = r3["rob3_ul_in10"], r3["rob3_dl_in10"]
        out.update(_pkt_stats(self.run.prb, self.prb_t, sec - 1, sec, "prb"))
        return out
