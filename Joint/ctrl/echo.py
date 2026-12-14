"""GTP-U echo of both PSAs for the joint controller: input, history, and the two questions of the rules.
The echo goes from the I-UPF to the PSA. It does not use the radio, so a slow echo shows a slow core path (N9).
It does not see a queue on N6 behind the PSA (pilot P3, notes/phase6-joint-controller.md section 3.2).

Input: echo.csv of the run folder (Joint/exp/echo_log.py: "t,exit,rtt_ms", one row per second and PSA; an empty rtt_ms =
no answer within 0.8 s). No file: no values."""
import collections
import statistics

HIST_S = 60   # s of echoes kept


class EchoTail:
    def __init__(self, path):
        self.path, self.pos, self.part = path, 0, ""

    def read(self):
        """New rows since the last call: list of (send time, "a" | "b", ms or None for a lost echo)."""
        try:
            with open(self.path, encoding="ascii", errors="replace") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        lines = (self.part + data).split("\n")
        self.part = lines.pop()
        out = []
        for line in lines:
            v = line.split(",")
            try:
                out.append((float(v[0]), v[1], float(v[2]) if v[2] else None))
            except (IndexError, ValueError):   # header
                continue
        return out


class EchoHistory:
    """Echo times of the last HIST_S and their reference: the median of the echoes sent from t0 to cal_end."""
    def __init__(self, t0, cal_end):
        self.t0, self.cal_end = t0, cal_end
        self.hist = {"a": collections.deque(), "b": collections.deque()}
        self.cal = {"a": [], "b": []}

    def add(self, rows, now):
        for t, x, ms in rows:
            if x not in self.hist:
                continue
            self.hist[x].append((t, ms))
            if ms is not None and self.t0 <= t < self.cal_end:
                self.cal[x].append(ms)
        for h in self.hist.values():
            while h and h[0][0] < now - HIST_S:
                h.popleft()

    def ref(self, x):
        return statistics.median(self.cal[x]) if self.cal[x] else None

    def last(self, x, n, now, max_age_s):
        """The last n echoes of PSA x that are not older than max_age_s: list of ms or None (lost)."""
        return [ms for t, ms in list(self.hist[x])[-n:] if now - t <= max_age_s]


def text(v):
    """Echo times for a reason: "10.08/lost"."""
    return "/".join("lost" if x is None else f"{x:.2f}" for x in v)


def state(m, cfg):
    """For C1 (decided by Ali on 13 Dec 2026). m: metrics of the PSA. Returns (state, text):
    "high"    the last echo_n echoes are all more than echo_ms above the reference (a lost echo counts as high)
    "low"     at least one of them is not
    "unknown" no reference or fewer than echo_n recent echoes: a stopped echo tool does not switch C1 off."""
    v, ref = m.get("echo") or [], m.get("echo_ref")
    if ref is None or len(v) < cfg["echo_n"]:
        return "unknown", "echo of PSA-A unknown"
    txt = f"echo of PSA-A {text(v)} ms (ref {ref:.2f} + {cfg['echo_ms']:g} ms)"
    return ("high" if all(x is None or x > ref + cfg["echo_ms"] for x in v) else "low"), txt


def fast(m, cfg):
    """True: the last echo_n echoes all came back and are at most echo_ms above their reference. False: one is lost or
    slower. None: no reference or fewer than echo_n recent echoes."""
    v, ref = m.get("echo") or [], m.get("echo_ref")
    if ref is None or len(v) < cfg["echo_n"]:
        return None
    return all(x is not None and x <= ref + cfg["echo_ms"] for x in v)
