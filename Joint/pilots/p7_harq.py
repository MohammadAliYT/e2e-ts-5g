#!/usr/bin/env python3
"""Pilot P7 (p7-harq-log.sh): why does the DU count a data block as delivered that UE2 never got?

  p7_harq.py <ue2.log> <du1.log> <du2.log>     prints "P7 PASS|FAIL <detail>" and information lines. Exit code 1 if not PASS.
  p7_harq.py --fix <ue2.log> <du1.log> <du2.log> <robot-irtt.json>     the same for the test of oai-ue-dl-type-order.patch (FIX=1), see below.

Hypothesis ("one signal"): the DU puts the feedback of two blocks into one signal. UE2 misses the grant of block 2 and confirms only
block 1. "1 block, received" and "2 blocks, both received" are the same signal (cyclic shift 6:
upstream/oai/openair1/PHY/nr_phy_common/inc/nr_sequences_tables.h table1_mcs, table2_mcs), so the DU reads "both received".
The other possible cause ("no signal"): UE2 sends nothing, and the DU reads "received" from the signal of the other cell.

The log lines come from oai-du-harq-log.patch (tx, rx) and oai-ue-harq-log.patch (grant, send). A frame number comes back after
10.24 s, so lines belong together only if their times are also less than 2 s apart.

Result of 14 Dec 15:43: the hypothesis is wrong (0 blocks wrongly counted as delivered). Instead UE2 takes a new block for a repeat:
nr_ue_process_dci_dl_11 (upstream/oai/openair2/LAYER2/NR_MAC_UE/nr_ue_procedures.c) gives get_cw_info() the type of the block before it
sets it. After a SIB1 grant in the same slot the type is still SI, and the new-data mark (NDI) is not stored. UE2 then confirms the next
block of this HARQ process but does not deliver it (NR_IF_Module.c handle_dlsch). "--fix" counts these wrong marks and the late packets."""
import bisect
import collections
import json
import re
import sys

NEAR_S = 2.0
MIN_FALSE = 30        # fewer false confirmations: no decision
MIN_SHARE = 0.9       # share of the cause that confirms the hypothesis
BIG_SRB1 = 100        # bytes of SRB1 in one block: an RRC message (a handover command), not only an RLC status
MIN_RISK = 300        # --fix: fewer blocks in the SIB1 slot while UE2 reads SIB1: no decision (run of 14 Dec: 1556)
MIN_PKT = 5000        # --fix: fewer packets of UE2 while it reads SIB1: no decision (run of 14 Dec: about 32000)
MAX_SHARE = 0.01      # --fix: wrong marks per block at risk, and packets with LATE_MS or more (run of 14 Dec: 0.97 and 0.06)
LATE_MS = 30
READ_S = 0.03         # UE2 reads SIB1 at a time t if a failed SIB1 is at most this far from t (SIB1 comes every 20 ms)
SIB1 = re.compile(r"(\d{10}\.\d+) .*Got NACK on NR-BCCH-DL-SCH-Message \(SIB1\)")
LINE = re.compile(r"(\d{10}\.\d+) .*\[e2e-ts harq\] (tx|rx|grant|send) (\d+\.\d+) UE (\w+) (.*)")


def parse(text):
    """kind -> list of dicts: t, at (frame.slot), ue (RNTI) and the named values of the line."""
    out = collections.defaultdict(list)
    for m in LINE.finditer(text):
        w = re.sub("\x1b.*", "", m[5]).split()
        out[m[2]].append({"t": float(m[1]), "at": m[3], "ue": m[4], **dict(zip(w[::2], w[1::2]))})
    return out


class Index:
    def __init__(self, rows, *keys):
        self.keys, self.d = keys, collections.defaultdict(list)
        for r in rows:
            self.d[tuple(r[k] for k in keys)].append(r)

    def get(self, t, *key):
        """The row with this key that is nearest in time, else None."""
        r = min(self.d.get(key, ()), key=lambda x: abs(x["t"] - t), default=None)
        return r if r and abs(r["t"] - t) < NEAR_S else None


def blocks(ue, dus):
    """One dict for each block that a DU sent to UE2 while UE2 listened: got, confirmed (as the DU reads it), cause."""
    grant, send = Index(ue["grant"], "ue", "at", "pid"), Index(ue["send"], "ue", "at")
    last = {}             # RNTI -> time of the last line of UE2 with it: later blocks go to a UE that has left
    for r in ue["grant"] + ue["send"]:
        last[r["ue"]] = max(last.get(r["ue"], 0), r["t"])
    out = []
    for n, du in enumerate(dus, 1):
        rx = Index(du["rx"], "ue", "at", "pid")
        for b in du["tx"]:
            if b["t"] > last.get(b["ue"], 0):
                continue
            g, s, f = grant.get(b["t"], b["ue"], b["at"], b["pid"]), send.get(b["t"], b["ue"], b["fb"]), rx.get(b["t"], b["ue"], b["fb"], b["pid"])
            nr = int(b["nr"])
            good = g is not None and s is not None and bool(int(s["value"]) >> (nr - 1) & 1)
            r = {"t": b["t"], "du": n, "at": b["at"], "srb1": int(b["srb1"]), "nr": nr, "grant": g is not None, "good": good,
                 "read": f is not None, "bits": int(f["bits"]) if f else 0, "confirmed": f is not None and f["ok"] == "1", "cause": ""}
            if r["confirmed"] and not good:
                r["cause"] = ("no signal" if s is None else
                              "one signal" if g is None and r["bits"] == 2 and nr == 2 and s["bits"] == "1" and s["value"] == "1" else "other")
            out.append(r)
    return out


def evaluate(ue_text, du_texts):
    b = blocks(parse(ue_text), [parse(x) for x in du_texts])
    miss, false = [x for x in b if not x["grant"]], [x for x in b if x["cause"]]
    c = collections.Counter(x["cause"] for x in false)
    txt = (f"{len(b)} blocks for UE2, {len(miss)} grants missed, {len(false)} blocks wrongly counted as delivered: "
           f"one signal for two blocks {c['one signal']}, UE2 sent nothing {c['no signal']}, other {c['other']}")
    info = []
    for bits, nr in sorted({(x["bits"], x["nr"]) for x in miss}):
        m = [x for x in miss if (x["bits"], x["nr"]) == (bits, nr)]
        info.append(f"missed grant, block {nr} of {bits or '?'} in its feedback: {len(m)}, of these counted as delivered {sum(x['confirmed'] for x in m)}")
    big = [x for x in b if x["srb1"] >= BIG_SRB1]
    info.append(f"blocks with an RRC message (handover command): {len(big)}, block 2 of 2: {sum((x['bits'], x['nr']) == (2, 2) for x in big)}, "
                f"missed {sum(not x['grant'] for x in big)}, missed and counted as delivered {sum(bool(x['cause']) for x in big)}")
    info += [f"   LOST RRC message: DU{x['du']} t={x['t']:.3f} slot {x['at']}, {x['srb1']} bytes, cause: {x['cause']}" for x in big if x["cause"]]
    if len(false) < MIN_FALSE:
        return False, f"no decision, want {MIN_FALSE} wrong confirmations; {txt}", info
    return c["one signal"] >= MIN_SHARE * len(false), txt, info


def marks(ue_text):
    """(RNTI, slot, HARQ process) -> list of (time, True if UE2 took the block for a repeat). With another block size than before, OAI
    logs "NDI indicates re-transmission" directly before the grant line and writes "new 1", but does not deliver the block either."""
    out, warned = collections.defaultdict(list), False
    for line in ue_text.split("\n"):
        if "NDI indicates re-transmission" in line:
            warned = True
            continue
        m = LINE.search(line + "\n")
        if m and m[2] == "grant":
            w = re.sub("\x1b.*", "", m[5]).split()
            v = dict(zip(w[::2], w[1::2]))
            out[(m[4], m[3], v["pid"])].append((float(m[1]), warned or v["new"] == "0"))
            warned = False
    return out


def evaluate_fix(ue_text, du_texts, irtt):
    """Test of oai-ue-dl-type-order.patch. irtt: the JSON result of the packet flow of UE2."""
    sib = sorted(float(m[1]) for m in SIB1.finditer(ue_text))

    def reads(t):
        i = bisect.bisect_left(sib, t - READ_S)
        return i < len(sib) and sib[i] < t + READ_S

    mark, risk, hit, wrong, new = marks(ue_text), 0, 0, 0, 0
    for du in map(parse, du_texts):
        last = {}
        for b in du["tx"]:
            key = (b["ue"], b["pid"])
            before, last[key] = last.get(key), b
            got = min(mark.get((b["ue"], b["at"], b["pid"]), ()), key=lambda x: abs(x[0] - b["t"]), default=None)
            if b["round"] != "0" or got is None or abs(got[0] - b["t"]) >= NEAR_S:
                continue
            new += 1
            wrong += got[1]
            f, s = map(int, before["at"].split(".")) if before else (1, 1)
            if s == 0 and f % 2 == 0 and before["round"] == "0" and reads(before["t"]):   # SSB and SIB1: slot 0 of the even frames
                risk += 1
                hit += got[1]
    delay = [(reads(x["timestamps"]["server"]["send"]["wall"] / 1e9), x["delay"]["receive"] / 1e6) for x in irtt["round_trips"] if x["lost"] == "false"]
    late = {r: (sum(d > LATE_MS for q, d in delay if q == r), sum(q == r for q, _ in delay)) for r in (True, False)}
    txt = (f"{wrong} of {new} new blocks taken for a repeat by UE2; after a block in the SIB1 slot while it reads SIB1: {hit} of {risk}; "
           f"DL packets later than {LATE_MS} ms while it reads SIB1: {late[True][0]} of {late[True][1]}, other time: {late[False][0]} of {late[False][1]}")
    if risk < MIN_RISK or late[True][1] < MIN_PKT:
        return False, f"no decision, want {MIN_RISK} blocks and {MIN_PKT} packets while UE2 reads SIB1; {txt}", []
    return wrong <= MAX_SHARE * risk and late[True][0] <= MAX_SHARE * late[True][1], txt, []


def main():
    fix = sys.argv[1] == "--fix"
    if fix:
        del sys.argv[1]
    t = []
    for p in sys.argv[1:4]:
        with open(p, errors="replace") as f:
            t.append(f.read())
    if fix:
        with open(sys.argv[4]) as f:
            ok, txt, info = evaluate_fix(t[0], t[1:], json.load(f))
    else:
        ok, txt, info = evaluate(t[0], t[1:])
    print(f"P7 {'PASS' if ok else 'FAIL'} {txt}")
    for x in info:
        print(f"   {x}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
