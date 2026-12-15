"""Live view of a running joint run: the same attributes as dataset.run.Run, made from the files while the runner
writes them. Python 3 standard library only. Reads only; it never writes into the run folder.

Difference to the offline view (dataset.run.Run), by design:
  UE2 packets and probe packets: offline they come from robot-irtt.json and probe-irtt.json, which irtt writes only at
  the end. Live they come from robot-live.txt and probe-live.txt (one line per reply, as the controller reads them,
  Core/ctrl/inputs.py IrttTail). These lines have no send time. IrttLive estimates it from the read time and the rtt.
  A packet without a reply after LOST_AFTER_S counts as lost (delay inf), as a packet without a delay in joint_eval.
ML/live/parity.py measures the effect of this difference after the run.
"""
import csv
import io
import os
import re
import time

from dataset.run import num

_DUR = re.compile(r"([0-9.]+)(ns|µs|us|ms|s|m|h)")
_UNIT_MS = {"ns": 1e-6, "µs": 1e-3, "us": 1e-3, "ms": 1.0, "s": 1e3, "m": 6e4, "h": 3.6e6}
_KV = re.compile(r"(\w+)=(\S+)")
LOST_AFTER_S = 0.25


def go_dur_ms(text):
    """Go duration text ("44.2µs", "1.5ms") to ms. None if it is not a duration (for example "n/a")."""
    parts = _DUR.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return sum(float(n) * _UNIT_MS[u] for n, u in parts)


class Tail:
    """New complete lines of a growing text file."""

    def __init__(self, path):
        self.path, self.pos, self.part = path, 0, ""

    def lines(self):
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except FileNotFoundError:
            return []
        out = (self.part + data).split("\n")
        self.part = out.pop()
        return out


class CsvTail(Tail):
    """New complete rows of a growing CSV file as dicts. Lines that start with '#' are left out."""

    def __init__(self, path, delimiter=","):
        super().__init__(path)
        self.cols, self.delim = None, delimiter

    def rows(self):
        out = []
        for ln in self.lines():
            if not ln or ln.startswith("#"):
                continue
            vals = ln.split() if self.delim == " " else next(csv.reader(io.StringIO(ln)))
            if self.cols is None:
                self.cols = vals
            elif len(vals) == len(self.cols):
                out.append(dict(zip(self.cols, vals)))
        return out


class IrttLive:
    """Packets of one irtt client from its live text file.

    Send time of a reply: irtt does not keep an exact schedule (send time - seq * interval drifts by up to 310 ms in
    one run, robot-irtt.json of joint-story-joint-new-20261215-120129). Thus offset(seq) = send time - seq * interval is
    estimated for each read: e = read time - rtt - seq * interval is >= the true offset (the line is read after the
    reply arrived), and the smallest e of one read (the reply that arrived last before the read) is close to it. All
    replies of that read get this offset. A packet without a reply gets the offset of the reply before it."""

    def __init__(self, path, interval_s):
        self.tail, self.iv = Tail(path), interval_s
        self.got = {}                 # seq -> (UL ms, DL ms, offset s)
        self.off_last = None

    def read(self, now):
        batch = []
        for ln in self.tail.lines():
            if not ln.startswith("seq="):
                continue
            kv = dict(_KV.findall(ln))
            try:
                seq = int(kv["seq"])
            except (KeyError, ValueError):
                continue
            sd, rd, rtt = go_dur_ms(kv.get("sd", "")), go_dur_ms(kv.get("rd", "")), go_dur_ms(kv.get("rtt", ""))
            batch.append((seq, sd, rd, rtt))
        e = [now - (rtt or 0) / 1000 - seq * self.iv for seq, _, _, rtt in batch]
        if not e:
            return
        off = min(e)
        inf = float("inf")
        for seq, sd, rd, _ in batch:
            self.got[seq] = (sd if sd is not None else inf, rd if rd is not None else inf, off)
        self.off_last = off

    def packets(self, now):
        """(send time, UL ms, DL ms) of all packets sent until now - LOST_AFTER_S, and of the later ones with a reply.
        A packet without a reply in this time counts as lost (delay inf)."""
        if self.off_last is None:
            return []
        last = int((now - LOST_AFTER_S - self.off_last) / self.iv)
        top = max(last, max(self.got, default=-1))
        inf, out, off = float("inf"), [], None
        for s in range(0, top + 1):
            g = self.got.get(s)
            if g is not None:
                off = g[2]
                out.append((s * self.iv + off, g[0], g[1]))
            elif s <= last:
                o = off if off is not None else self.off_last
                out.append((s * self.iv + o, inf, inf))
        return out


class LiveRun:
    """Same attributes as dataset.run.Run that dataset.features.Features needs. refresh(now) reads the new lines (call it
    often: the read time of an irtt reply sets the send time estimate). prepare(now) makes the packet lists."""

    def __init__(self, path, probe_ms=None):
        self.dir = path.rstrip("/")
        self.name = os.path.basename(self.dir)
        self.set = {}
        self.read_settings()
        self.mode = self.set.get("mode", "")
        self.scenario = self.set.get("scenario", "")
        self.t0, self.tend = num(self.set.get("t0")), num(self.set.get("tend"))
        self.events, self.labels = [], []
        self.ran, self.ran_state, self.echo, self.queue, self.cnt = [], [], [], [], []
        self._t = {k: CsvTail(os.path.join(self.dir, k)) for k in ("ran.csv", "ran_state.csv", "echo.csv", "queue.csv")}
        self._cnt = CsvTail(os.path.join(self.dir, "counters.csv"), " ")
        pms = probe_ms or num(self.set.get("PROBE_MS")) or 20
        self._rob = IrttLive(os.path.join(self.dir, "robot-live.txt"), 0.010)    # Core/exp/lib/measure.sh m_robot
        self._prb = IrttLive(os.path.join(self.dir, "probe-live.txt"), pms / 1000)
        self.rob, self.prb = [], []

    def f(self, name):
        return os.path.join(self.dir, name)

    def read_settings(self):
        try:
            with open(os.path.join(self.dir, "settings.txt")) as f:
                self.set = dict(ln.rstrip("\n").split("=", 1) for ln in f if "=" in ln)
        except OSError:
            pass
        self.t0, self.tend = num(self.set.get("t0")), num(self.set.get("tend"))

    def refresh(self, now=None):
        now = time.time() if now is None else now
        self.ran += self._t["ran.csv"].rows()
        self.ran_state += self._t["ran_state.csv"].rows()
        self.echo += self._t["echo.csv"].rows()
        self.queue += self._t["queue.csv"].rows()
        self.cnt += [{k: num(v) for k, v in r.items()} for r in self._cnt.rows()]
        self._rob.read(now)
        self._prb.read(now)

    def prepare(self, now=None):
        """Packet lists for dataset.features.Features (once per second: this builds the whole list)."""
        now = time.time() if now is None else now
        self.rob, self.prb = self._rob.packets(now), self._prb.packets(now)
