#!/usr/bin/env python3
"""Offline replay of the core controller on a recorded run (no lab, no NEF). Test of a refactor: run the old and the
new code on the same runs and compare the decision logs (Core/ctrl/test/refactor_check.sh).

The controller code is not changed. The replay replaces only what is outside the controller:
  - clock: time.time() and time.sleep() use a simulated time that starts at the start time in <run>/ctrl.log;
  - input files: each irtt line of <run>/robot-live.txt and probe-live.txt is written to a new run folder at its
    arrival time (client receive time of the same sequence number in <run>/<flow>-irtt.json; irtt 0.9.0 writes the
    line when the reply arrives); each row of <run>/counters.csv is written at its time stamp (column t);
  - NEF: urllib.request.urlopen answers POST with 201 and a Location header, DELETE with 204 (as in the runs of
    8 Dec: every request was accepted).
The configuration comes from the header of <run>/decisions.csv ("# name=value"), t0 and the duration from ctrl.log.
Variants (environment variables of the replay, to reach branches that the recorded runs do not reach):
  REPLAY_NEF=fail          the NEF answers each POST with 500 (MOVE refused: PSA-B blocked)
  REPLAY_COUNTERS=none     only the header of counters.csv (a move is never confirmed: RETURN, PSA-B blocked)
  REPLAY_SET="E2E_X=v ..." set controller variables after the header values (for example E2E_POLICY=stay)
Usage: python3 -I replay_ctrl.py <controller code folder> <recorded run folder> <output folder>
Output: <output folder>/decisions.csv and ctrl-ti.log of the replay.
"""
import bisect, io, json, os, re, sys, time, urllib.error, urllib.request

code, run, out = (os.path.abspath(a) for a in sys.argv[1:4])
os.makedirs(out, exist_ok=True)

cfg = {}
for line in open(os.path.join(run, "decisions.csv")):
    if not line.startswith("# "):
        break
    k, v = line[2:].rstrip("\n").split("=", 1)
    cfg[k] = v
log = open(os.path.join(run, "ctrl.log")).read()
m = re.search(r"core_ctrl: start ([0-9.]+), ([0-9.]+) s", log)
t_start, dur = float(m[1]), float(m[2])
m = re.search(r"calibration until ([0-9.]+)", log)
if m:
    t0 = float(m[1]) - float(cfg["cal_s"])
else:   # runs before the minimum rules (8 Dec, before 21:00): t0 from the first step of timeline.log
    tl = os.path.join(run, "timeline.log")
    m = re.search(r"t=([0-9.]+) \(at [0-9.]+ s\) [^:]*: ([0-9.]+)", open(tl).read()) if os.path.exists(tl) else None
    t0 = float(m[2]) - float(m[1]) if m else t_start

env = {"E2E_RUN_DIR": out, "E2E_CTRL_DURATION_S": f"{dur:g}", "E2E_T0": repr(t0)}
for k, v in cfg.items():
    if k in ("flows", "t0", "duration_s", "rob_gpsi", "rob_desc", "cam_gpsi", "cam_desc"):
        continue
    env["E2E_" + k.upper()] = v
for f in ("rob", "cam"):
    env[f"E2E_{f.upper()}_GPSI"], env[f"E2E_{f.upper()}_DESC"] = cfg[f"{f}_gpsi"], cfg[f"{f}_desc"]
for kv in os.environ.get("REPLAY_SET", "").split():
    k, v = kv.split("=", 1)
    env[k] = v
os.environ.update(env)

# events (time, file name, text), written in time order
ev = []
for name, js in (("robot-live.txt", "robot-irtt.json"), ("probe-live.txt", "probe-irtt.json")):
    arr = {r["seqno"]: r["timestamps"]["client"]["receive"]["wall"] / 1e9
           for r in json.load(open(os.path.join(run, js)))["round_trips"] if r["lost"] == "false"}
    last = 0.0
    for line in open(os.path.join(run, name), encoding="utf-8", errors="replace"):
        mm = re.match(r"seq=(\d+) ", line)
        if mm and int(mm[1]) in arr:
            last = arr[int(mm[1])]
            ev.append((last, name, line))
        elif not mm:
            ev.append((last if last else 0.0, name, line))
rows = open(os.path.join(run, "counters.csv")).read().splitlines(True)
ev.append((0.0, "counters.csv", rows[0]))
for r in (rows[1:] if os.environ.get("REPLAY_COUNTERS") != "none" else []):
    try:
        ev.append((float(r.split()[0]), "counters.csv", r))
    except (ValueError, IndexError):
        pass
ev.sort(key=lambda e: e[0])
times = [e[0] for e in ev]
state = {"now": t_start, "i": 0}
fh = {n: open(os.path.join(out, n), "w", encoding="utf-8") for n in ("robot-live.txt", "probe-live.txt", "counters.csv")}


def feed():
    j = bisect.bisect_right(times, state["now"])
    for _, n, text in ev[state["i"]:j]:
        fh[n].write(text)
    for f in fh.values():
        f.flush()
    state["i"] = max(state["i"], j)


def fake_time():
    return state["now"]


def fake_sleep(s):
    state["now"] += max(0.0, s)
    feed()


class _Resp:
    def __init__(self, status, loc=""):
        self.status, self.headers = status, {"Location": loc}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_sid = [0]


def fake_urlopen(req, timeout=None):
    if req.get_method() == "POST":
        if os.environ.get("REPLAY_NEF") == "fail":
            raise urllib.error.HTTPError(req.full_url, 500, "replay", {}, None)
        _sid[0] += 1
        return _Resp(201, f"{req.full_url}/{_sid[0]}")
    return _Resp(204)


time.time, time.sleep, urllib.request.urlopen = fake_time, fake_sleep, fake_urlopen
feed()
sys.path.insert(0, code)
import core_ctrl  # noqa: E402
sys.stdout = io.StringIO()
rc = core_ctrl.main()
sys.stdout = sys.__stdout__
print(f"replay {os.path.basename(run)}: exit code {rc}")
