"""Read one run folder of the joint runner (results/joint/<timeline>-<mode>-<time>/). Python 3 standard library only.

Files and columns: Joint/exp/DATA.md. This module only reads. It does not import code of Joint/, Core/ or Controller/.
"""
import csv
import json
import math
import os


def num(v):
    """Float or None (empty, text, NaN)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def table(path):
    """Rows of a CSV file as dicts. Lines that start with '#' are left out. [] without a file."""
    return list(csv.DictReader(ln for ln in text(path).splitlines() if not ln.startswith("#")))


class Run:
    """The files of one run that the ML part needs, read once."""

    def __init__(self, path):
        self.dir = path.rstrip("/")
        self.name = os.path.basename(self.dir)
        self.set = dict(ln.split("=", 1) for ln in text(self.f("settings.txt")).splitlines() if "=" in ln)
        self.t0, self.tend = num(self.set.get("t0")), num(self.set.get("tend"))
        self.mode = self.set.get("mode", "")
        self.scenario = self.set.get("scenario") or self.name.rsplit(f"-{self.mode}-", 1)[0]
        self.events = table(self.f("events.csv"))
        self.labels = table(self.f("labels.csv"))
        self.ran = table(self.f("ran.csv"))
        self.ran_state = table(self.f("ran_state.csv"))
        self.echo = table(self.f("echo.csv"))
        self.queue = table(self.f("queue.csv"))
        rows = [ln.split() for ln in text(self.f("counters.csv")).splitlines()]
        self.cnt = [dict(zip(rows[0], map(num, r))) for r in rows[1:] if len(r) == len(rows[0])] if rows else []
        self.rob = self._irtt("robot-irtt.json")
        self.prb = self._irtt("probe-irtt.json")

    def f(self, name):
        return os.path.join(self.dir, name)

    def _irtt(self, name):
        """Packets of an irtt client as (send time in epoch s, UL delay ms, DL delay ms). A packet without a delay
        (lost) has the delay inf, as in Joint/exp/joint_eval.py kpis()."""
        try:
            trips = json.loads(text(self.f(name)))["round_trips"]
        except (ValueError, KeyError, TypeError):
            return []
        out = []
        for r in trips:
            t = r["timestamps"]["client"]["send"]["wall"] / 1e9
            d = r.get("delay", {})
            out.append((t, d["send"] / 1e6 if "send" in d else math.inf, d["receive"] / 1e6 if "receive" in d else math.inf))
        out.sort()
        return out
