#!/usr/bin/env python3
"""Offline replay of the joint controller on a recorded joint run (no lab, no NEF). Copy of Core/ctrl/test/replay_ctrl.py
with the additional inputs: echo.csv, ran.csv, ran_state.csv. Only the clock, the input files and the NEF are simulated.
The recorded network does not react to the replay: a move that the recorded run did not make is "not confirmed".
The configuration comes from the header of <run>/decisions.csv; t0 and the duration from ctrl.log.
Variants (environment variables):
  REPLAY_SET="E2E_X=v ..." set controller variables after the header values (for example E2E_EARLY_HO=on)
  REPLAY_ECHO=model        echo.csv for a run of phase 5, which has none: 0.08 ms, plus the N9 delay of PSA-A from
                           timeline.log (pilot P3: 10 ms N9 delay raised the echo of PSA-A by 10.00 ms)
  REPLAY_NEF=fail, REPLAY_COUNTERS=none   as in replay_ctrl.py
  REPLAY_ADVICE=<file>     advice of the ML advisor (format of ml_advice.csv, for example from ML/train/oof_advice.py), written
                           to <output>/ml_advice.csv at its t_done; use with REPLAY_SET="E2E_ML_ADVICE=on"
  REPLAY_NOISE=recorded    noise of both DUs (PRACH I0) from noise_du1 and noise_du2 of <run>/ran_decide.csv, as the recorded
                           controller read it. Without it, noise.py reads the files of the last lab start (results/f1-smoke):
                           the block of the left DU (left_du.py) is then wrong and the replay adds handovers back to that DU
Usage: python3 -I -B Joint/ctrl/test/replay_joint.py <controller code folder> <run folder> <output folder>
The code folder is Joint/ctrl, or an older version of the joint controller (core_ctrl.py with E2E_POLICY=joint).
Output: decisions.csv, ran_decide.csv, ctrl-ti.log, ho-cmd.txt (handover commands)."""
import bisect, csv, io, json, os, re, sys, time, urllib.error, urllib.request

code, run, out = (os.path.abspath(a) for a in sys.argv[1:4])
os.makedirs(out, exist_ok=True)

cfg = {}
for line in open(os.path.join(run, "decisions.csv")):
    if not line.startswith("# "):
        break
    k, v = line[2:].rstrip("\n").split("=", 1)
    cfg[k] = v
log = open(os.path.join(run, "ctrl.log")).read()
m = re.search(r"_ctrl: start ([0-9.]+), ([0-9.]+) s", log)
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
# GTP-U echo (joint runs): a row is written when the answer comes, or after the time limit of 0.8 s
ep, echo = os.path.join(run, "echo.csv"), []
if os.path.exists(ep):
    for r in open(ep).read().splitlines()[1:]:
        v = r.split(",")
        if len(v) == 3:
            echo.append((float(v[0]), v[1], float(v[2]) if v[2] else None))
elif os.environ.get("REPLAY_ECHO") == "model":
    steps = [(0.0, 0.0)]
    for line in open(os.path.join(run, "timeline.log")):
        mm = (re.search(r"n9 [0-9.]+: ([0-9.]+) n9 ([0-9.]+) ok", line)       # core-run.sh
              or re.match(r"([0-9.]+) t=\d+ n9_step ([0-9.]+) ok", line))        # Joint/pilots/lib.sh
        if mm:
            steps.append((float(mm[1]), float(mm[2])))
    for k in range(int(dur) + 2):
        t = t0 - 0.7 + k
        n9 = [d for s, d in steps if s <= t][-1]
        echo += [(t, "a", 0.08 + n9), (t, "b", 0.08)]
for t, x, ms in echo:
    ev.append((t + (800.0 if ms is None else ms) / 1000, "echo.csv", f"{t:.6f},{x},{'' if ms is None else f'{ms:.3f}'}\n"))
# rows of the xApp (joint runs), for E2E_POLICY=joint: written just after each full second. The handover command goes to a
# normal file. The recorded network does not react: a handover is confirmed only if the recorded UE made it too.
for name in ("ran.csv", "ran_state.csv"):
    p = os.path.join(run, name)
    if os.path.exists(p):
        lines = open(p).read().splitlines(True)
        ev.append((0.0, name, lines[0]))
        for ln in lines[1:]:
            ev.append((int(ln.split(",", 1)[0]) + 0.005, name, ln))
adv = os.environ.get("REPLAY_ADVICE")
if adv:
    lines = open(adv).read().splitlines(True)
    ev.append((0.0, "ml_advice.csv", lines[0]))
    i_td = lines[0].rstrip("\n").split(",").index("t_done")
    for ln in lines[1:]:
        ev.append((float(ln.rstrip("\n").split(",")[i_td]), "ml_advice.csv", ln))
os.environ["E2E_CMD"] = os.path.join(out, "ho-cmd.txt")
open(os.environ["E2E_CMD"], "w").close()
ev.sort(key=lambda e: e[0])
times = [e[0] for e in ev]
state = {"now": t_start, "i": 0}
fh = {n: open(os.path.join(out, n), "w", encoding="utf-8") for n in ("robot-live.txt", "probe-live.txt", "counters.csv", "echo.csv",
                                                                "ran.csv", "ran_state.csv", "ml_advice.csv")}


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
ctrl = __import__("joint_ctrl" if os.path.exists(os.path.join(code, "joint_ctrl.py")) else "core_ctrl")
if os.environ.get("REPLAY_NOISE") == "recorded":
    rec = {}
    with open(os.path.join(run, "ran_decide.csv")) as f:
        for r in csv.DictReader(ln for ln in f if not ln.startswith("#")):
            rec[int(float(r["t_ctrl"]))] = (r["noise_du1"], r["noise_du2"])

    def read_recorded(self, t):
        for d, x in zip(("du1", "du2"), rec.get(int(t), ("", ""))):
            if x:
                self.last[d] = (t, float(x))
                if self.t0 <= t < self.cal_end:
                    self.cal[d].append(float(x))

    ctrl.noise.Noise.read = read_recorded
sys.stdout = io.StringIO()
rc = ctrl.main()
sys.stdout = sys.__stdout__
print(f"replay {os.path.basename(run)}: exit code {rc}")
