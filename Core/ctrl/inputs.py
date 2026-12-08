"""Controller inputs (phase 5, Stage 5): irtt live output and per-flow DN counters.

Design: notes/adr/ADR-001-core-only-controller.md, section 2.5 (the controller measures its inputs itself,
because free5GC v4.3.0 gives an AF no monitoring data).

IrttTail reads the new lines of an irtt client output file (Core/exp/lib/measure.sh, <p>-live.txt) at each window.
Line form (irtt 0.9.0, format "seq=%d rtt=%s%s%s ipdv=%s%s"):
    seq=1 rtt=44.2µs rd=18.7µs sd=25.5µs ipdv=8.4µs
sd = send delay (UL one-way), rd = receive delay (DL one-way). Values are Go durations (ns, µs, ms, s).
irtt writes no line for a lost packet: a lost packet is a missing sequence number (hypothesis, check in the first
lab run: compare with the "lost" count of the irtt JSON). The window of a packet is the window in which the
controller reads its line (no time stamp in the line).

Counters reads the last row of the counters file of the runner (Core/exp/lib/measure.sh, m_sampler: header
$COUNTER_HEADER, then "<epoch> <packets>..." once per second) and gives the packets since the last read.
"""
import collections
import math
import os
import re
import time

_DUR = re.compile(r"([0-9.]+)(ns|µs|us|ms|s|m|h)")
_UNIT_MS = {"ns": 1e-6, "µs": 1e-3, "us": 1e-3, "ms": 1.0, "s": 1e3, "m": 6e4, "h": 3.6e6}
_KV = re.compile(r"(\w+)=(\S+)")


def go_dur_ms(text):
    """Go duration text ("44.2µs", "1.5ms", "1m2.5s") to ms. None if it is not a duration (for example "n/a")."""
    parts = _DUR.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return sum(float(n) * _UNIT_MS[u] for n, u in parts)


def pct(values, p):
    """Percentile p (0-100) with the nearest-rank method. None for an empty list."""
    if not values:
        return None
    v = sorted(values)
    return v[max(0, math.ceil(p / 100 * len(v)) - 1)]


class IrttTail:
    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.part = ""      # an incomplete last line, kept for the next read
        self.max_seq = -1   # highest sequence number read so far
        # (read time, UL in deadline, DL in deadline, UL one-way ms, DL one-way ms); a lost packet: (t, False, False,
        # None, None)
        self.hist = collections.deque()
        self.deadline_ms = None

    def read(self, deadline_ms, now=None):
        """Statistics of the replies read since the last call: dict with n, lost, ul_p50, ul_p90, ul_in, ul_min,
        dl_p50, dl_p90, dl_in, dl_min (in = share in % within the deadline; a lost packet counts as a miss, as
        tools/irtt-summary.py; min = fastest packet), seq_lo, seq_hi (lowest and highest sequence number of the
        replies). Empty values are None."""
        ul, dl, new_seq, seqs = [], [], 0, []
        prev_max = self.max_seq
        now = time.time() if now is None else now
        self.deadline_ms = deadline_ms
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            data = ""
        lines = (self.part + data).split("\n")
        self.part = lines.pop()
        for line in lines:
            if not line.startswith("seq="):
                continue
            kv = dict(_KV.findall(line))
            try:
                seq = int(kv["seq"])
            except (KeyError, ValueError):
                continue
            if seq > prev_max:
                new_seq += 1
            seqs.append(seq)
            self.max_seq = max(self.max_seq, seq)
            sd, rd = go_dur_ms(kv.get("sd", "")), go_dur_ms(kv.get("rd", ""))
            if sd is not None:
                ul.append(sd)
            if rd is not None:
                dl.append(rd)
            self.hist.append((now, sd is not None and sd <= deadline_ms, rd is not None and rd <= deadline_ms, sd, rd))
        lost = max(0, (self.max_seq - prev_max) - new_seq) if prev_max >= 0 else 0
        self.hist.extend([(now, False, False, None, None)] * lost)
        while self.hist and self.hist[0][0] < now - 60:
            self.hist.popleft()
        n = len(ul) if ul else len(dl)

        def share(vals):
            tot = len(vals) + lost
            return None if tot == 0 else 100.0 * sum(v <= deadline_ms for v in vals) / tot

        return {"n": n, "lost": lost,
                "ul_p50": pct(ul, 50), "ul_p90": pct(ul, 90), "ul_in": share(ul), "ul_min": min(ul, default=None),
                "dl_p50": pct(dl, 50), "dl_p90": pct(dl, 90), "dl_in": share(dl), "dl_min": min(dl, default=None),
                "seq_lo": min(seqs, default=None), "seq_hi": max(seqs, default=None)}


    def share_since(self, t_from):
        """Packets read after t_from (time.time()): (n, UL share %, DL share %) within the deadline of the
        last read; a lost packet counts as a miss. (0, None, None) if there is none. Input of rule C4 (probe on
        PSA-A over a sliding window)."""
        h = [x for x in self.hist if x[0] > t_from]
        if not h:
            return 0, None, None
        return len(h), 100.0 * sum(x[1] for x in h) / len(h), 100.0 * sum(x[2] for x in h) / len(h)

    def min_since(self, t_from):
        """Packets read after t_from (time.time()): (n, UL minimum ms, DL minimum ms) of the one-way delays (the
        fastest packet; a lost packet counts in n only). (0, None, None) if there is none. Input of the minimum
        rules (C1: robot UL; C4: probe; notes/phase5-stage5-core-ctrl.md section 8)."""
        h = [x for x in self.hist if x[0] > t_from]
        ul = [x[3] for x in h if x[3] is not None]
        dl = [x[4] for x in h if x[4] is not None]
        return len(h), min(ul, default=None), min(dl, default=None)


class Counters:
    def __init__(self, path):
        self.path = path
        self.cols = None
        self.last = None    # last row as dict column -> packets

    def _last_row(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 4096))
                tail = f.read().decode("ascii", "replace").splitlines()
                if self.cols is None:
                    f.seek(0)
                    self.cols = f.readline().decode("ascii", "replace").split()
        except FileNotFoundError:
            return None
        if not self.cols or len(tail) < 1:
            return None
        row = tail[-1].split()
        if len(row) != len(self.cols) or row[0] == self.cols[0]:
            return None
        out = {}
        for c, v in zip(self.cols, row):
            try:
                out[c] = float(v)
            except ValueError:
                out[c] = None
        return out

    def read(self, window_s=1.0):
        """Packets per window since the last read for each counter column (rob_ul_a, ...). None for an unknown
        value. The sampler period (about 1.006 s: iptables-save plus "sleep 1") is not the controller window
        (1.000 s), so the phase drifts: a read can find the same last row again, and the next read then finds
        two new rows. Run idle-ctrl-20261208-123622 (8 Dec): at t = 1796729815.616 the controller read 1 ms
        after the sampler wrote and saw 0 robot packets, while 100 robot replies arrived in that window. Thus:
        the same row again gives None (unknown, not 0), and each difference is scaled to one window with the
        row time stamps."""
        row = self._last_row()
        if row is None:
            return {}
        prev = self.last
        if prev is not None and row.get("t") == prev.get("t"):
            return {c: None for c in row if c != "t"}
        self.last = row
        if prev is None or not row.get("t") or not prev.get("t"):
            return {c: None for c in row if c != "t"}
        k = window_s / (row["t"] - prev["t"])
        return {c: (None if row[c] is None or prev.get(c) is None else round((row[c] - prev[c]) * k))
                for c in row if c != "t"}
